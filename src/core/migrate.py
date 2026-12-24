"""
One-shot import of the flat ``magnets_YYYY-MM-DD.txt`` files into SQLite.

Usage:
    python -m src.core.migrate --magnets-dir data/magnets --db-path data/bind.db
        [--ambiguous-titles hold|decode|literal]

Two writers produced these files, one magnet link per line, in the same shape
``magnet:?xt=urn:btih:{hash}&dn={title}`` followed by ``&tr={tracker}`` for
each tracker:

* v1.0 wrote the title as it was: spaces, ``&``, ``+`` and ``%`` included.
* v1.1.0 and later wrote it through ``quote_plus`` (a space becomes ``+``,
  other special characters become ``%XX``).

A title field that holds a character ``quote_plus`` never writes (a space or
``&``, for example) can only be v1.0, and is kept as written. A field with
neither ``+`` nor ``%`` reads the same either way. Any other field reads
differently under each writer. It is always
ambiguous, and ``--ambiguous-titles`` decides: ``hold`` (the default) leaves
it out and reports where it is, ``decode`` or ``literal`` imports it with
that reading. See docs/legacy-import.md.

A file named for a date that does not exist (February 31) is skipped whole,
and a line that is not valid UTF-8 is skipped on its own. Both are counted and
reported, and the import then exits with 3. The original files never change.
"""

import argparse
import logging
import os
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import unquote_plus

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("migrate")

AMBIGUOUS_CHOICES = ("hold", "decode", "literal")

# Both writers put the hash first and the title second.
_RE_LINE = re.compile(r"magnet:\?xt=urn:btih:(?P<hash>[^&]*)&dn=(?P<rest>.*)", re.IGNORECASE)
_RE_HASH = re.compile(r"[0-9a-fA-F]{40}")
# Everything quote_plus can write: unreserved characters, + for a space, %XX.
_RE_ENCODED = re.compile(r"(?:[A-Za-z0-9_.~+-]|%[0-9A-Fa-f]{2})*")
_RE_DATE = re.compile(r"magnets_(\d{4}-\d{2}-\d{2})\.txt$")
# What the "surrogateescape" error handler turns undecodable bytes into. Valid
# UTF-8 never decodes to these.
_RE_UNDECODABLE = re.compile(r"[\udc80-\udcff]")
# Files or lines named in one log message; the count always covers all of them.
_MAX_LISTED = 20

Row = tuple[str, str, str, str, None]


@dataclass
class ImportSummary:
    """What an import found. Counts are lines unless noted."""

    files: int = 0  # files read; those with an impossible date are not
    verified: int = 0  # distinct hashes found in the archive, existing ones included
    literal: int = 0  # titles only v1.0 could have written, kept as written
    decoded: int = 0  # encoded titles decoded
    ambiguous: int = 0  # titles that read differently
    held: list[str] = field(default_factory=list)  # file:line of ambiguous titles left out
    bad_hash: int = 0  # magnet lines whose hash is not exactly 40 hex digits
    # all nonblank lines not imported for format reasons, bad_hash and invalid_utf8 included
    skipped: int = 0
    invalid_dates: int = 0  # files
    invalid_utf8: int = 0  # lines
    # Keep only the examples we will print, even for a whole damaged file.
    misdated_files: list[str] = field(default_factory=list)
    damaged_lines: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not (self.held or self.skipped or self.invalid_dates or self.invalid_utf8)


def _is_calendar_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _split_line(line: str) -> tuple[str, str] | str:
    """
    Return (lowercase hash, raw title field) for a well-formed line.

    Otherwise return why not: ``"hash"`` when the hash is not exactly 40 hex
    digits (a longer one must not stand in for a valid key), ``"format"`` for
    anything else.
    """
    m = _RE_LINE.fullmatch(line.strip())
    if not m:
        return "format"
    if not _RE_HASH.fullmatch(m["hash"]):
        return "hash"
    # Trackers follow the title. quote_plus writes & as %26, so in encoded
    # titles the first "&tr=" always ends the title.
    title_field = m["rest"].split("&tr=", 1)[0]
    if not title_field:
        return "format"
    return m["hash"].lower(), title_field


def _decoded(title_field: str) -> str | None:
    """The title as the encoding writer meant it, or None if it could not have written it."""
    if not _RE_ENCODED.fullmatch(title_field):
        return None
    try:
        return unquote_plus(title_field, errors="strict")
    except UnicodeDecodeError:
        return None


def _parse_line(line: str, date_str: str) -> Row | None:
    """
    Parse one line on its own, without the context of its file.

    A title only v1.0 could have written is kept as written; any other is
    decoded. The importer requires a choice for ambiguous titles.
    """
    parsed = _split_line(line)
    if isinstance(parsed, str):
        return None
    info_hash, title_field = parsed
    decoded = _decoded(title_field)
    return _row(info_hash, title_field if decoded is None else decoded, date_str)


def _row(info_hash: str, title: str, date_str: str) -> Row:
    from src.core.storage import strip_xml_control_chars

    collected_at = f"{date_str}T00:00:00.000Z"
    return (info_hash, strip_xml_control_chars(title), date_str, collected_at, None)


def migrate(magnets_dir: str, db_path: str, ambiguous_titles: str = "hold") -> ImportSummary:
    if ambiguous_titles not in AMBIGUOUS_CHOICES:
        raise ValueError(f"ambiguous_titles must be one of {', '.join(AMBIGUOUS_CHOICES)}")
    from src.core.storage import _open

    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)

    with closing(_open(db_path)) as conn:
        return _migrate_files(conn, magnets_dir, ambiguous_titles)


def _rows_from_file(
    path: str, name: str, date_str: str, ambiguous: str, summary: ImportSummary
) -> list[Row]:
    """Rows to import from one file; counts go into ``summary``."""
    rows: list[Row] = []
    # surrogateescape marks damaged bytes without stopping, so one bad line
    # does not cost its neighbours.
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        for lineno, line in enumerate(f, 1):
            if _RE_UNDECODABLE.search(line):
                summary.skipped += 1
                summary.invalid_utf8 += 1
                if summary.invalid_utf8 <= _MAX_LISTED:
                    summary.damaged_lines.append(f"{name}:{lineno}")
                continue
            parsed = _split_line(line)
            if isinstance(parsed, str):
                if line.strip():
                    summary.skipped += 1
                    if parsed == "hash":
                        summary.bad_hash += 1
                continue
            info_hash, title_field = parsed
            decoded = _decoded(title_field)
            if decoded is None:
                summary.literal += 1
                title = title_field
            elif decoded == title_field:
                title = title_field
            else:
                summary.ambiguous += 1
                if ambiguous == "hold":
                    summary.held.append(f"{name}:{lineno}")
                    continue
                if ambiguous == "decode":
                    summary.decoded += 1
                    title = decoded
                else:
                    summary.literal += 1
                    title = title_field
            rows.append(_row(info_hash, title, date_str))
    return rows


def _migrate_files(
    conn: sqlite3.Connection, magnets_dir: str, ambiguous: str = "hold"
) -> ImportSummary:
    from src.core.storage import _SCHEMA_DDL

    for stmt in _SCHEMA_DDL:
        conn.execute(stmt)

    summary = ImportSummary()
    # glob silently ignores directory read errors, including a missing source.
    files = sorted(name for name in os.listdir(magnets_dir) if _RE_DATE.fullmatch(name))
    if not files:
        logger.info("No magnet files found — nothing to migrate.")
        return summary

    rows: list[Row] = []
    for name in files:
        path = os.path.join(magnets_dir, name)
        date_str = name.removeprefix("magnets_").removesuffix(".txt")
        if not _is_calendar_date(date_str):
            summary.invalid_dates += 1
            if summary.invalid_dates <= _MAX_LISTED:
                summary.misdated_files.append(name)
            continue
        summary.files += 1
        try:
            rows.extend(_rows_from_file(path, name, date_str, ambiguous, summary))
        except OSError as e:
            logger.error("Migration stopped while reading %s: %s", path, e)
            raise

    parsed = len(rows)
    hashes = list({r[0] for r in rows})
    distinct = len(hashes)
    logger.info(f"Parsed {parsed} lines, {distinct} distinct hashes from {summary.files} files")

    conn.execute("BEGIN")
    try:
        conn.executemany(
            "INSERT OR IGNORE INTO magnets"
            " (info_hash, title, collected_date, collected_at, source)"
            " VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        verified = 0
        for start in range(0, len(hashes), 500):
            batch = hashes[start : start + 500]
            placeholders = ",".join("?" for _ in batch)
            verified += conn.execute(
                f"SELECT COUNT(*) FROM magnets WHERE info_hash IN ({placeholders})", batch
            ).fetchone()[0]
        if verified != distinct:
            raise RuntimeError(
                f"Row count mismatch: verified={verified} distinct_hashes={distinct}"
            )
        conn.execute("INSERT INTO magnets_fts(magnets_fts) VALUES ('rebuild')")
        conn.execute("ANALYZE")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    summary.verified = verified
    logger.info(f"Verified {verified} imported hashes (including any already in the archive)")
    _report(summary, ambiguous)
    return summary


def _listed(names: list[str], count: int) -> str:
    more = count - _MAX_LISTED
    return ", ".join(names[:_MAX_LISTED]) + (f", and {more} more" if more > 0 else "")


def _report(summary: ImportSummary, ambiguous: str) -> None:
    """Log the title counts and anything left for review. Never logs titles."""
    logger.info(
        "Titles: %d kept as written (v1.0), %d decoded (v1.1.0 and later), %d ambiguous titles",
        summary.literal,
        summary.decoded,
        summary.ambiguous,
    )
    if summary.ambiguous and ambiguous != "hold":
        logger.warning(
            "Imported %d ambiguous titles with --ambiguous-titles %s.",
            summary.ambiguous,
            ambiguous,
        )
    if summary.held:
        logger.warning(
            "Held back %d ambiguous titles (file:line %s). Each reads differently as "
            "a v1.0 title and as an encoded title. "
            "Review them, then run again with --ambiguous-titles decode or literal.",
            len(summary.held),
            _listed(summary.held, len(summary.held)),
        )
    if summary.misdated_files:
        logger.warning(
            "Skipped %d files with invalid calendar dates (%s). "
            "Nothing in them was imported. Import a copy named with the right date.",
            summary.invalid_dates,
            _listed(summary.misdated_files, summary.invalid_dates),
        )
    if summary.damaged_lines:
        logger.warning(
            "Skipped %d lines that are not valid UTF-8 (file:line %s). "
            "Repair them in a copy, then import the copy.",
            summary.invalid_utf8,
            _listed(summary.damaged_lines, summary.invalid_utf8),
        )
    if summary.bad_hash:
        logger.warning(
            "Skipped %d lines whose hash is not exactly 40 hexadecimal digits.",
            summary.bad_hash,
        )
    other_skipped = summary.skipped - summary.invalid_utf8 - summary.bad_hash
    if other_skipped:
        logger.warning(
            "Skipped %d unrecognized nonblank lines. Keep and review the originals.",
            other_skipped,
        )
    if summary.complete:
        logger.info("Migration complete. Keep the original files until you verify the archive.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate BIND flat files to SQLite")
    parser.add_argument("--magnets-dir", default="data/magnets")
    parser.add_argument("--db-path", default="data/bind.db")
    parser.add_argument(
        "--ambiguous-titles",
        choices=AMBIGUOUS_CHOICES,
        default="hold",
        help=(
            "Titles that read differently as v1.0 and as encoded text: "
            "hold leaves them out and lists them (default), "
            "decode reads + as a space and %%XX as a character, literal keeps them as written."
        ),
    )
    args = parser.parse_args(argv)
    summary = migrate(args.magnets_dir, args.db_path, args.ambiguous_titles)
    # 3: finished, but some lines or files need review (argparse uses 2 for bad arguments).
    return 0 if summary.complete else 3


if __name__ == "__main__":
    sys.exit(main())
