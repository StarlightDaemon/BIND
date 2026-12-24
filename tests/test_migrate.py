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


# F-D23-6: v1.0 wrote titles as they were; v1.1.0 and later encoded them.

TRACKERS = ("udp://tracker.example.org:1337/announce", "udp://other.example.net:6969")


def _hash(n):
    return f"{n:040x}"


def _v1_line(info_hash, title, trackers=TRACKERS):
    """The v1.0 writer: raw title, then the trackers."""
    return f"magnet:?xt=urn:btih:{info_hash}&dn={title}" + "".join(f"&tr={t}" for t in trackers)


def _titles(db):
    conn = sqlite3.connect(db)
    try:
        return dict(conn.execute("SELECT info_hash, title FROM magnets"))
    finally:
        conn.close()


V1_TITLES = [
    "Pride & Prejudice",
    "C++ Fundamentals",
    "100% Done",
    "Q&A",  # no space, but & only appears raw
    "Tom+Jerry & Friends",
    "Café au lait, 2nd ed. (Unabridged)",
    "Ends with a tracker-like &tr",
]

ENCODED_TITLES = [
    "Pride & Prejudice",
    "C++ Fundamentals",
    "100% Done",
    "Q&A",
    "a+b=c?d#e",
    "Café au lait",
    "Plain",
]


def test_v1_raw_titles_are_kept_as_written(tmp_path):
    from src.core.migrate import migrate

    lines = [_v1_line(_hash(i), title) for i, title in enumerate(V1_TITLES)]
    lines.append(_v1_line(_hash(99), "No trackers at all", trackers=[]))
    (tmp_path / "magnets_2025-12-20.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    db = str(tmp_path / "bind.db")
    summary = migrate(str(tmp_path), db)
    titles = _titles(db)
    for i, title in enumerate(V1_TITLES):
        assert titles[_hash(i)] == title
    assert titles[_hash(99)] == "No trackers at all"
    assert summary.complete
    assert summary.literal == len(V1_TITLES) + 1
    assert summary.decoded == summary.ambiguous == 0


def test_encoded_titles_round_trip(tmp_path):
    from src.core.magnet import generate_magnet
    from src.core.migrate import migrate

    lines = [generate_magnet(_hash(i), t, TRACKERS) for i, t in enumerate(ENCODED_TITLES)]
    (tmp_path / "magnets_2026-02-01.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    db = str(tmp_path / "bind.db")
    summary = migrate(str(tmp_path), db, ambiguous_titles="decode")
    assert _titles(db) == {_hash(i): t for i, t in enumerate(ENCODED_TITLES)}
    assert summary.complete
    assert summary.literal == 0
    assert summary.ambiguous == summary.decoded > 0


def test_v1_and_encoded_files_side_by_side(tmp_path):
    from src.core.magnet import generate_magnet
    from src.core.migrate import migrate

    (tmp_path / "magnets_2025-12-31.txt").write_text(
        _v1_line(_hash(1), "C++ Fundamentals") + "\n" + _v1_line(_hash(2), "Dune") + "\n"
    )
    (tmp_path / "magnets_2026-01-10.txt").write_text(
        generate_magnet(_hash(3), "C++ Fundamentals", TRACKERS) + "\n"
    )
    db = str(tmp_path / "bind.db")
    summary = migrate(str(tmp_path), db, ambiguous_titles="decode")
    assert _titles(db) == {
        _hash(1): "C++ Fundamentals",
        _hash(2): "Dune",
        _hash(3): "C++ Fundamentals",
    }
    assert summary.complete


def _mixed_file(tmp_path):
    """A v1.0 file that also holds titles either writer could have written."""
    lines = [
        _v1_line(_hash(1), "Pride & Prejudice"),
        _v1_line(_hash(2), "C++"),  # v1.0 "C++" or encoded "C  "?
        _v1_line(_hash(3), "Dune"),  # reads the same either way
        _v1_line(_hash(4), "Great+Audiobook"),  # encoded "Great Audiobook"?
    ]
    (tmp_path / "magnets_2026-01-09.txt").write_text("\n".join(lines) + "\n")


def test_ambiguous_titles_are_held_and_reported(tmp_path, caplog):
    from src.core.migrate import main, migrate

    _mixed_file(tmp_path)
    db = str(tmp_path / "bind.db")
    caplog.set_level("INFO", logger="migrate")
    summary = migrate(str(tmp_path), db)
    assert _titles(db) == {_hash(1): "Pride & Prejudice", _hash(3): "Dune"}
    assert summary.ambiguous == 2
    assert summary.held == ["magnets_2026-01-09.txt:2", "magnets_2026-01-09.txt:4"]
    assert not summary.complete
    assert "Held back 2 ambiguous titles" in caplog.text
    assert "magnets_2026-01-09.txt:2, magnets_2026-01-09.txt:4" in caplog.text
    assert "Great+Audiobook" not in caplog.text
    assert "Migration complete" not in caplog.text
    assert main(["--magnets-dir", str(tmp_path), "--db-path", db]) == 3


@pytest.mark.parametrize(
    ("choice", "c_title", "great_title"),
    [("literal", "C++", "Great+Audiobook"), ("decode", "C  ", "Great Audiobook")],
)
def test_explicit_choice_imports_held_titles(tmp_path, choice, c_title, great_title):
    from src.core.migrate import main, migrate

    _mixed_file(tmp_path)
    db = str(tmp_path / "bind.db")
    migrate(str(tmp_path), db)  # first run holds the two titles back
    args = ["--magnets-dir", str(tmp_path), "--db-path", db, "--ambiguous-titles", choice]
    assert main(args) == 0
    assert _titles(db) == {
        _hash(1): "Pride & Prejudice",
        _hash(2): c_title,
        _hash(3): "Dune",
        _hash(4): great_title,
    }
    assert main(args) == 0  # repeatable


def test_invalid_choice_is_refused(tmp_path):
    from src.core.migrate import main, migrate

    with pytest.raises(ValueError, match="ambiguous_titles"):
        migrate(str(tmp_path), str(tmp_path / "bind.db"), "guess")
    with pytest.raises(SystemExit):
        main(["--ambiguous-titles", "guess"])


@pytest.mark.parametrize(
    ("hash_text", "reason"),
    [
        ("a" * 39, "hash"),
        ("a" * 41, "hash"),
        ("a" * 39 + "g", "hash"),
        ("a" * 40 + "0" * 24, "hash"),
        ("", "hash"),
    ],
)
def test_hash_must_be_exactly_40_hex_digits(hash_text, reason):
    from src.core.migrate import _parse_line, _split_line

    line = f"magnet:?xt=urn:btih:{hash_text}&dn=Title"
    assert _split_line(line) == reason
    assert _parse_line(line, "2026-01-01") is None


def test_exact_40_digit_hash_is_accepted_and_lowercased():
    from src.core.migrate import _split_line

    upper = "ABCDEF0123" * 4
    assert _split_line(f"magnet:?xt=urn:btih:{upper}&dn=Title&tr=x") == (upper.lower(), "Title")
    assert _split_line(f"magnet:?xt=urn:btih:{upper}") == "format"
    assert _split_line(f"magnet:?xt=urn:btih:{upper}&dn=&tr=x") == "format"


def test_malformed_hash_cannot_take_a_valid_key(tmp_path, caplog):
    from src.core.migrate import migrate

    (tmp_path / "magnets_2026-01-01.txt").write_text(
        _v1_line("a" * 41, "Bad") + "\n" + _v1_line("b" * 39, "Short") + "\n"
    )
    (tmp_path / "magnets_2026-01-02.txt").write_text(_v1_line("a" * 40, "Good") + "\n")
    db = str(tmp_path / "bind.db")
    caplog.set_level("INFO", logger="migrate")
    summary = migrate(str(tmp_path), db)
    assert _titles(db) == {"a" * 40: "Good"}
    assert summary.bad_hash == 2
    assert summary.skipped == 2
    assert not summary.complete
    assert "Skipped 2 lines whose hash is not exactly 40" in caplog.text


def test_parse_line_without_file_context():
    from src.core.migrate import _parse_line

    raw = _parse_line(_v1_line(_hash(1), "Pride & Prejudice"), "2026-01-01")
    encoded = _parse_line(f"magnet:?xt=urn:btih:{_hash(1)}&dn=Pride+%26+Prejudice", "2026-01-01")
    assert raw is not None and raw[1] == "Pride & Prejudice"
    assert encoded is not None and encoded[1] == "Pride & Prejudice"


def test_decoded_control_characters_are_removed(tmp_path):
    from src.core.migrate import migrate

    (tmp_path / "magnets_2026-02-01.txt").write_text(
        f"magnet:?xt=urn:btih:{_hash(1)}&dn=Bell%07+Book\n"
    )
    db = str(tmp_path / "bind.db")
    migrate(str(tmp_path), db, ambiguous_titles="decode")
    assert _titles(db) == {_hash(1): "Bell Book"}


def test_undecodable_percent_escapes_are_kept_as_written(tmp_path):
    from src.core.migrate import migrate

    # %FF is not UTF-8, so quote_plus cannot have written it.
    (tmp_path / "magnets_2026-02-01.txt").write_text(
        f"magnet:?xt=urn:btih:{_hash(1)}&dn=Odd%FF+Title\n"
    )
    db = str(tmp_path / "bind.db")
    summary = migrate(str(tmp_path), db)
    assert _titles(db) == {_hash(1): "Odd%FF+Title"}
    assert summary.literal == 1


@pytest.mark.parametrize("title", ["C++", "Book+One", "100%20"])
def test_ambiguous_title_alone_cannot_identify_the_writer(tmp_path, title):
    from src.core.migrate import migrate

    name = "magnets_2025-10-01.txt"
    (tmp_path / name).write_text(_v1_line(_hash(1), title) + "\n")
    db = str(tmp_path / "bind.db")
    summary = migrate(str(tmp_path), db)
    assert summary.held == [f"{name}:1"]
    assert not _titles(db)
    assert migrate(str(tmp_path), db, ambiguous_titles="literal").complete
    assert _titles(db) == {_hash(1): title}
