import sqlite3
from unittest.mock import MagicMock, patch

import pytest


def test_migrate_skips_files_without_date_in_name(tmp_path):
    from src.core.migrate import migrate

    magnet_dir = tmp_path / "magnets"
    magnet_dir.mkdir()
    # File with name that doesn't match magnets_YYYY-MM-DD.txt
    (magnet_dir / "notadate.txt").write_text(
        "magnet:?xt=urn:btih:abc123def456789012345678901234567890abcd&dn=Test\n"
    )
    db_path = str(tmp_path / "bind.db")
    migrate(str(magnet_dir), db_path)
    conn = sqlite3.connect(db_path)
    count = conn.execute("SELECT COUNT(*) FROM magnets").fetchone()[0]
    conn.close()
    assert count == 0  # skipped the bad filename


def test_migrate_stops_on_read_error_and_can_be_retried(tmp_path, caplog):
    from contextlib import closing

    from src.core.migrate import migrate

    first = tmp_path / "magnets_2024-01-01.txt"
    second = tmp_path / "magnets_2024-01-02.txt"
    first.write_text(f"magnet:?xt=urn:btih:{'a' * 40}&dn=First\n")
    second.write_text(f"magnet:?xt=urn:btih:{'b' * 40}&dn=Second\n")
    db = str(tmp_path / "bind.db")
    real_open = open

    def read_file(path, **kwargs):
        if str(path) == str(second):
            raise PermissionError("permission denied")
        return real_open(path, **kwargs)

    caplog.set_level("INFO", logger="migrate")
    with patch("builtins.open", side_effect=read_file), pytest.raises(PermissionError):
        migrate(str(tmp_path), db)
    assert second.name in caplog.text
    assert "Migration complete" not in caplog.text
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM magnets").fetchone()[0] == 0
        migrate(str(tmp_path), db)
        assert conn.execute("SELECT COUNT(*) FROM magnets").fetchone()[0] == 2


def test_missing_input_directory_is_an_error(tmp_path):
    from src.core.migrate import migrate

    with pytest.raises(FileNotFoundError):
        migrate(str(tmp_path / "missing"), str(tmp_path / "bind.db"))


def test_migrate_rollback_on_executemany_error(tmp_path):
    from src.core import storage
    from src.core.migrate import migrate

    magnet_dir = tmp_path / "magnets"
    magnet_dir.mkdir()
    (magnet_dir / "magnets_2024-01-01.txt").write_text(
        "magnet:?xt=urn:btih:abc123def456789012345678901234567890abcd&dn=Test\n"
    )
    db_path = str(tmp_path / "bind.db")

    class ConnectionProxy:
        def __init__(self, real_conn):
            self._conn = real_conn

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def executemany(self, sql, seq_of_parameters):
            raise Exception("db error")

    original_open = storage._open

    def mock_open(path):
        conn = original_open(path)
        return ConnectionProxy(conn)

    with patch("src.core.storage._open", side_effect=mock_open):
        with pytest.raises(Exception, match="db error"):
            migrate(str(magnet_dir), db_path)


def test_migrate_raises_on_row_count_mismatch(tmp_path):
    from src.core import storage
    from src.core.migrate import migrate

    magnet_dir = tmp_path / "magnets"
    magnet_dir.mkdir()
    line = "magnet:?xt=urn:btih:abc123def456789012345678901234567890abcd&dn=Test\n"
    (magnet_dir / "magnets_2024-01-01.txt").write_text(line)
    db_path = str(tmp_path / "bind.db")

    class ConnectionProxy:
        def __init__(self, real_conn):
            self._conn = real_conn

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def execute(self, sql, *args, **kwargs):
            if "SELECT COUNT(*)" in sql:
                mock_cursor = MagicMock()
                mock_cursor.fetchone.return_value = [0]
                return mock_cursor
            return self._conn.execute(sql, *args, **kwargs)

    original_open = storage._open

    def mock_open(path):
        conn = original_open(path)
        return ConnectionProxy(conn)

    with patch("src.core.storage._open", side_effect=mock_open):
        with pytest.raises(RuntimeError, match="Row count mismatch"):
            migrate(str(magnet_dir), db_path)


def test_migrate_happy_path(tmp_path):
    from src.core.migrate import migrate

    magnet_dir = tmp_path / "magnets"
    magnet_dir.mkdir()
    line = "magnet:?xt=urn:btih:abc123def456789012345678901234567890abcd&dn=Test\n"
    (magnet_dir / "magnets_2024-01-01.txt").write_text(line)
    db_path = str(tmp_path / "bind.db")
    migrate(str(magnet_dir), db_path)
    conn = sqlite3.connect(db_path)
    count = conn.execute("SELECT COUNT(*) FROM magnets").fetchone()[0]
    conn.close()
    assert count == 1


def test_import_into_existing_archive_is_repeatable(tmp_path):
    from src.core.migrate import migrate
    from src.core.storage import MagnetStore

    db = str(tmp_path / "archive.db")
    store = MagnetStore(db)
    store.add_magnet("a" * 40, "Prior book", "2026-01-01")
    store.close()
    (tmp_path / "magnets_2026-01-02.txt").write_text(f"magnet:?xt=urn:btih:{'b' * 40}&dn=Imported")
    migrate(str(tmp_path), db)
    migrate(str(tmp_path), db)
    store = MagnetStore(db)
    try:
        assert {r["title"] for r in store.recent()} == {"Prior book", "Imported"}
    finally:
        store.close()


def test_migrate_reports_unrecognized_lines_without_logging_content(tmp_path, caplog):
    from src.core.migrate import migrate

    (tmp_path / "magnets_2026-01-02.txt").write_text(
        f"magnet:?xt=urn:btih:{'b' * 40}&dn=Imported\n\nprivate-invalid-line\n"
    )
    caplog.set_level("INFO", logger="migrate")
    migrate(str(tmp_path), str(tmp_path / "bind.db"))
    assert "Verified 1 imported hashes" in caplog.text
    assert "Skipped 1 unrecognized" in caplog.text
    assert "private-invalid-line" not in caplog.text
    assert "Migration complete" not in caplog.text
