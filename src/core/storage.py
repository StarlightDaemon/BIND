import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger("storage")

# XML 1.0 excludes most C0 controls, surrogate code points and U+FFFE/U+FFFF.
_XML_ILLEGAL_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def strip_xml_control_chars(text: str) -> str:
    """Remove characters that would make an XML document not well-formed."""
    return _XML_ILLEGAL_CHARS.sub("", text)


# One row per scrape job. ``result`` keeps its four historical values so older
# images and readers of the table still work. ``items_failed`` (added later,
# default 0) counts items that could not be saved: a 'success' row with
# items_failed > 0 is a partial save, and a 'failure' or 'timeout' row keeps
# the counts of what was saved and what failed before the job stopped.
_SCRAPE_RUNS_DDL = """CREATE TABLE {if_not_exists}scrape_runs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        run_at       TEXT NOT NULL,
        result       TEXT NOT NULL CHECK(result IN ('success', 'failure', 'empty', 'timeout')),
        items_new    INTEGER NOT NULL DEFAULT 0,
        duration_s   REAL    NOT NULL DEFAULT 0.0,
        items_failed INTEGER NOT NULL DEFAULT 0
    )"""

SCRAPE_RESULTS = ("success", "failure", "empty", "timeout")

_SCHEMA_DDL = [
    """CREATE TABLE IF NOT EXISTS magnets (
        id              INTEGER PRIMARY KEY,
        info_hash       TEXT    NOT NULL,
        title           TEXT    NOT NULL,
        collected_date  TEXT    NOT NULL,
        collected_at    TEXT    NOT NULL,
        source          TEXT    DEFAULT NULL
    )""",
    _SCRAPE_RUNS_DDL.format(if_not_exists="IF NOT EXISTS "),
    """CREATE TABLE IF NOT EXISTS daemon_heartbeat (
        id           INTEGER PRIMARY KEY CHECK (id = 1),
        beat_at      TEXT    NOT NULL,
        state        TEXT    NOT NULL,
        interval_min INTEGER NOT NULL
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_magnets_info_hash ON magnets(info_hash)",
    "CREATE INDEX IF NOT EXISTS idx_magnets_date_id ON magnets(collected_date DESC, id DESC)",
    """CREATE VIRTUAL TABLE IF NOT EXISTS magnets_fts USING fts5(
        title,
        content='magnets',
        content_rowid='id',
        tokenize='trigram'
    )""",
    """CREATE TRIGGER IF NOT EXISTS magnets_ai AFTER INSERT ON magnets BEGIN
        INSERT INTO magnets_fts(rowid, title) VALUES (new.id, new.title);
    END""",
    """CREATE TRIGGER IF NOT EXISTS magnets_ad AFTER DELETE ON magnets BEGIN
        INSERT INTO magnets_fts(magnets_fts, rowid, title) VALUES('delete', old.id, old.title);
    END""",
    """CREATE TRIGGER IF NOT EXISTS magnets_au AFTER UPDATE ON magnets BEGIN
        INSERT INTO magnets_fts(magnets_fts, rowid, title) VALUES('delete', old.id, old.title);
        INSERT INTO magnets_fts(rowid, title) VALUES(new.id, new.title);
    END""",
]


def _open(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    for pragma in [
        "PRAGMA journal_mode = WAL",
        "PRAGMA synchronous = NORMAL",
        "PRAGMA busy_timeout = 5000",
        "PRAGMA temp_store = MEMORY",
        "PRAGMA cache_size = -20000",
        "PRAGMA foreign_keys = ON",
    ]:
        conn.execute(pragma)
    return conn


def _probe(db_path: str) -> sqlite3.Connection:
    """Open, validate, and return the connection — caller owns it."""
    conn = _open(db_path)
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        if mode != "wal":
            conn.close()
            raise RuntimeError(
                f"WAL mode not accepted (got '{mode}') — "
                "data directory may be on a network filesystem (e.g. WSL2 /mnt/)"
            )
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS _bind_fts_probe USING fts5(x, tokenize=trigram)"
        )
        conn.execute("DROP TABLE IF EXISTS _bind_fts_probe")
    except RuntimeError:
        raise
    except Exception as e:
        conn.close()
        raise RuntimeError(f"Storage probe failed: {e}") from e
    return conn


def _upgrade_schema(conn: sqlite3.Connection) -> None:
    """Bring an older scrape_runs table up to date, keeping every row.

    - Adds 'timeout' to the result CHECK constraint (table rebuild).
    - Adds the ``items_failed`` column (additive; older images ignore it and
      their four-column inserts get the default 0).
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='scrape_runs'"
    ).fetchone()
    if row and "'timeout'" not in row[0]:
        conn.execute("ALTER TABLE scrape_runs RENAME TO _scrape_runs_old")
        conn.execute(_SCRAPE_RUNS_DDL.format(if_not_exists=""))
        conn.execute(
            "INSERT INTO scrape_runs (id, run_at, result, items_new, duration_s)"
            " SELECT id, run_at, result, items_new, duration_s FROM _scrape_runs_old"
        )
        conn.execute("DROP TABLE _scrape_runs_old")
        logger.info("Upgraded scrape_runs schema: added 'timeout' result variant")
    columns = {r[1] for r in conn.execute("PRAGMA table_info(scrape_runs)")}
    if columns and "items_failed" not in columns:
        conn.execute("ALTER TABLE scrape_runs ADD COLUMN items_failed INTEGER NOT NULL DEFAULT 0")
        logger.info("Upgraded scrape_runs schema: added items_failed column")


class MagnetStore:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn = _probe(db_path)
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            self._init_schema()
            _upgrade_schema(self._conn)
            self._conn.commit()
        except BaseException:
            # Closing the connection rolls back every DDL and data change.
            self._conn.close()
            raise
        logger.info(f"MagnetStore ready at {db_path}")

    def _init_schema(self) -> None:
        for stmt in _SCHEMA_DDL:
            self._conn.execute(stmt)

    def close(self) -> None:
        self._conn.close()

    def add_magnet(
        self,
        info_hash: str,
        title: str,
        collected_date: str,
        source: str | None = None,
    ) -> bool:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        title = strip_xml_control_chars(title)
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO magnets (info_hash, title, collected_date, collected_at, source)"
            " VALUES (?, ?, ?, ?, ?)",
            (info_hash.lower(), title, collected_date, now, source),
        )
        return cur.rowcount > 0

    def has_hash(self, info_hash: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM magnets WHERE info_hash = ? LIMIT 1",
            (info_hash.lower(),),
        ).fetchone()
        return row is not None

    def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT info_hash, title, collected_date FROM magnets"
            " ORDER BY collected_date DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def search(
        self,
        query: str | None,
        page: int = 1,
        per_page: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        offset = (page - 1) * per_page

        if not query:
            rows = self._conn.execute(
                "SELECT info_hash, title, collected_date FROM magnets"
                " ORDER BY collected_date DESC, id DESC LIMIT ? OFFSET ?",
                (per_page, offset),
            ).fetchall()
            total = self._conn.execute("SELECT COUNT(*) FROM magnets").fetchone()[0]
            return [dict(r) for r in rows], total

        pattern = f"%{query}%"

        if len(query) < 3:
            # Short query: FTS trigram needs ≥3 chars; fall back to full scan
            rows = self._conn.execute(
                "SELECT info_hash, title, collected_date FROM magnets"
                " WHERE title LIKE ? COLLATE NOCASE"
                " ORDER BY collected_date DESC, id DESC LIMIT ? OFFSET ?",
                (pattern, per_page, offset),
            ).fetchall()
            total = self._conn.execute(
                "SELECT COUNT(*) FROM magnets WHERE title LIKE ? COLLATE NOCASE",
                (pattern,),
            ).fetchone()[0]
        else:
            rows = self._conn.execute(
                "SELECT info_hash, title, collected_date FROM magnets"
                " WHERE id IN (SELECT rowid FROM magnets_fts WHERE title LIKE ?)"
                " ORDER BY collected_date DESC, id DESC LIMIT ? OFFSET ?",
                (pattern, per_page, offset),
            ).fetchall()
            total = self._conn.execute(
                "SELECT COUNT(*) FROM magnets_fts WHERE title LIKE ?",
                (pattern,),
            ).fetchone()[0]

        return [dict(r) for r in rows], total

    def stats(self) -> dict[str, Any]:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        total = self._conn.execute("SELECT COUNT(*) FROM magnets").fetchone()[0]
        today_count = self._conn.execute(
            "SELECT COUNT(*) FROM magnets WHERE collected_date = ?",
            (today,),
        ).fetchone()[0]
        last_7 = self._conn.execute(
            "SELECT COUNT(*) FROM magnets WHERE date(collected_date) >= date('now', '-6 days')"
        ).fetchone()[0]
        last_30 = self._conn.execute(
            "SELECT COUNT(*) FROM magnets WHERE date(collected_date) >= date('now', '-29 days')"
        ).fetchone()[0]
        last_row = self._conn.execute(
            "SELECT collected_date FROM magnets ORDER BY collected_date DESC, id DESC LIMIT 1"
        ).fetchone()
        return {
            "total": total,
            "today": today_count,
            "last_7_days": last_7,
            "last_30_days": last_30,
            "last_date": last_row[0] if last_row else None,
        }

    def scrape_runs(self, limit: int = 30) -> list[Any]:
        """Latest runs, newest first.

        Each row is (run_at, result, items_new, duration_s, items_failed); the
        first four positions are unchanged for index-based readers.
        """
        return self._conn.execute(
            "SELECT run_at, result, items_new, duration_s, items_failed"
            " FROM scrape_runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def record_scrape_run(
        self, result: str, items_new: int, duration_s: float, items_failed: int = 0
    ) -> None:
        run_at = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            "INSERT INTO scrape_runs (run_at, result, items_new, duration_s, items_failed)"
            " VALUES (?, ?, ?, ?, ?)",
            (run_at, result, items_new, duration_s, items_failed),
        )

    def beat(self, state: str, interval_min: int) -> None:
        """Write the daemon liveness heartbeat (single row, id=1).

        Uses a short-lived connection rather than self._conn: the daemon writes
        beats from its main thread while a scrape job may be using self._conn on
        the executor thread (see ARCH-5 / wave 5-C). At a 30s cadence the
        per-call connect cost is negligible and avoids widening that window.
        """
        beat_at = datetime.now(timezone.utc).isoformat()
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute(
                "INSERT OR REPLACE INTO daemon_heartbeat (id, beat_at, state, interval_min)"
                " VALUES (1, ?, ?, ?)",
                (beat_at, state, interval_min),
            )
        finally:
            conn.close()

    def last_heartbeat(self) -> dict[str, Any] | None:
        """Return the latest heartbeat row, or None if the daemon never beat."""
        row = self._conn.execute(
            "SELECT beat_at, state, interval_min FROM daemon_heartbeat WHERE id = 1"
        ).fetchone()
        return dict(row) if row else None

    def daily_counts(self, days: int = 30) -> list[dict[str, Any]]:
        """Return per-day magnet counts for the last `days` days, zero-filled."""
        rows = self._conn.execute(
            "SELECT collected_date, COUNT(*) AS count FROM magnets"
            " WHERE date(collected_date) >= date('now', ?)"
            " GROUP BY collected_date ORDER BY collected_date ASC",
            (f"-{days - 1} days",),
        ).fetchall()
        counts: dict[str, int] = {r[0]: r[1] for r in rows}
        today = datetime.now(timezone.utc).date()
        result = []
        for i in range(days - 1, -1, -1):
            d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            result.append({"date": d, "count": counts.get(d, 0)})
        return result
