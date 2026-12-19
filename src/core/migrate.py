"""
One-shot migration from flat magnets_YYYY-MM-DD.txt files to SQLite.

Usage:
    python -m src.core.migrate --magnets-dir data/magnets --db-path data/bind.db
"""

import argparse
import logging
import os
import re
import sqlite3
from contextlib import closing
from urllib.parse import unquote_plus

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("migrate")

_RE_BTIH = re.compile(r"xt=urn:btih:([0-9a-fA-F]{40})", re.IGNORECASE)
_RE_DN = re.compile(r"[?&]dn=([^&]+)")
_RE_DATE = re.compile(r"magnets_(\d{4}-\d{2}-\d{2})\.txt$")


def _parse_line(line: str, date_str: str) -> tuple[str, str, str, str, None] | None:
    line = line.strip()
    if not line.startswith("magnet:"):
        return None
    m_hash = _RE_BTIH.search(line)
    m_dn = _RE_DN.search(line)
    if not m_hash or not m_dn:
        return None
    info_hash = m_hash.group(1).lower()
    title = unquote_plus(m_dn.group(1))
    collected_at = f"{date_str}T00:00:00.000Z"
    return (info_hash, title, date_str, collected_at, None)


def migrate(magnets_dir: str, db_path: str) -> None:
    from src.core.storage import _open

    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)

    with closing(_open(db_path)) as conn:
        _migrate_files(conn, magnets_dir)


def _migrate_files(conn: sqlite3.Connection, magnets_dir: str) -> None:
    from src.core.storage import _SCHEMA_DDL

    for stmt in _SCHEMA_DDL:
        conn.execute(stmt)

    # glob silently ignores directory read errors, including a missing source.
    files = sorted(name for name in os.listdir(magnets_dir) if _RE_DATE.fullmatch(name))
    if not files:
        logger.info("No magnet files found — nothing to migrate.")
        return

    rows: list[tuple[str, str, str, str, None]] = []
    skipped = 0
    for name in files:
        path = os.path.join(magnets_dir, name)
        date_str = name.removeprefix("magnets_").removesuffix(".txt")
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    row = _parse_line(line, date_str)
                    if row:
                        rows.append(row)
                    elif line.strip():
                        skipped += 1
        except OSError as e:
            logger.error("Migration stopped while reading %s: %s", path, e)
            raise

    parsed = len(rows)
    hashes = list({r[0] for r in rows})
    distinct = len(hashes)
    logger.info(f"Parsed {parsed} lines, {distinct} distinct hashes from {len(files)} files")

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

    logger.info(f"Verified {verified} imported hashes")
    if skipped:
        logger.warning(
            "Skipped %d unrecognized nonblank lines. Keep and review the originals.", skipped
        )
        return
    logger.info("Migration complete. Keep the original files until you verify the archive.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate BIND flat files to SQLite")
    parser.add_argument("--magnets-dir", default="data/magnets")
    parser.add_argument("--db-path", default="data/bind.db")
    args = parser.parse_args()
    migrate(args.magnets_dir, args.db_path)
