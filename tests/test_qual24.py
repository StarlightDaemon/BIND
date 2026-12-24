"""Regressions for the Unraid trial guide, manual triggers and the legacy import."""

import logging
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import schedule
from src.bind import DaemonContext, loop_tick, schedule_scrape_job
from src.config_manager import LiveConfig
from src.core.migrate import main, migrate

UNRAID_README = Path(__file__).resolve().parents[1] / "platforms" / "unraid" / "README.md"

# --- Unraid trial guide ------------------------------------------------------


def _checklist() -> str:
    text = UNRAID_README.read_text(encoding="utf-8")
    start = text.index("## Test on your Unraid server (checklist)")
    return text[start : text.index("\n## ", start + 1)]


def _commands(text: str) -> str:
    return "\n".join(re.findall(r"```bash\n(.*?)```", text, re.DOTALL))


def test_unraid_trial_commands_use_the_trial_values():
    commands = _commands(_checklist())
    for variable in ("${name:?}", "${data:?}", "${port:?}"):
        assert variable in commands
    assert "/mnt/" not in commands
    assert "5050/tcp" in commands  # container side only
    assert commands.count("5050") == commands.count("5050/tcp")
    assert not re.search(r"docker \w+[^\n]*\sbind(\s|$)", commands)


def test_unraid_trial_has_no_default_path_or_port_to_act_on():
    checklist = _checklist()
    assert "/mnt/" not in checklist
    assert ":5050`" not in checklist
    for field in ("**Name**", "**Repository**", "**Data Folder**", "**WebUI Port**"):
        assert field in checklist
    assert "Only the owner" in checklist
    assert "candidate **Repository**" in checklist
    assert "PUID" in checklist and "PGID" in checklist
    assert "SCRAPING_ENABLED=false" in checklist


def test_unraid_guide_never_suggests_ownership_changes_or_cache_paths():
    text = UNRAID_README.read_text(encoding="utf-8")
    assert not re.search(r"\bch(own|mod)\b", text)
    assert "/mnt/cache" not in text


# --- Manual triggers ---------------------------------------------------------


class _Daemon:
    """A real context, config file, trigger file and scheduler; a synthetic job."""

    def __init__(self, tmp_path, *, enabled: bool):
        schedule.clear()
        self.config = tmp_path / "config.env"
        self.trigger = tmp_path / ".trigger"
        self.runs = 0
        self.during_first_run = lambda: None
        self.set_enabled(True)
        self.ctx = DaemonContext(
            data_dir=str(tmp_path),
            interval=60,
            live_config=LiveConfig(config_path=str(self.config), env={}),
            run_job=self.job,
            maybe_beat=lambda **_: None,
            scraping_enabled=enabled,
        )
        if enabled:
            schedule_scrape_job(self.ctx)

    def set_enabled(self, value: bool) -> None:
        self.config.write_text(f"SCRAPING_ENABLED={'true' if value else 'false'}\n")

    def job(self) -> None:
        self.runs += 1
        if self.runs == 1:
            self.during_first_run()

    def make_due(self) -> None:
        schedule.jobs[0].next_run = datetime.now() - timedelta(seconds=1)


@pytest.fixture
def clean_schedule():
    schedule.clear()
    yield
    schedule.clear()


@pytest.mark.usefixtures("clean_schedule")
class TestManualTrigger:
    def test_disable_during_scheduled_job_drops_the_queued_trigger(self, tmp_path):
        daemon = _Daemon(tmp_path, enabled=True)

        def queue_then_disable():
            daemon.trigger.touch()
            daemon.set_enabled(False)

        daemon.during_first_run = queue_then_disable
        daemon.make_due()
        loop_tick(daemon.ctx)

        assert daemon.runs == 1
        assert not daemon.trigger.exists()

        assert not daemon.ctx.scraping_enabled
        assert not schedule.jobs
        daemon.set_enabled(True)  # the dropped request must not come back
        loop_tick(daemon.ctx)
        assert daemon.runs == 2  # the enable run only
        assert len(schedule.jobs) == 1

    def test_normal_manual_request_runs_once(self, tmp_path):
        daemon = _Daemon(tmp_path, enabled=True)
        daemon.trigger.touch()
        loop_tick(daemon.ctx)
        loop_tick(daemon.ctx)

        assert daemon.runs == 1
        assert not daemon.trigger.exists()

    def test_trigger_queued_before_enable_is_one_run(self, tmp_path):
        daemon = _Daemon(tmp_path, enabled=False)
        daemon.trigger.touch()
        loop_tick(daemon.ctx)
        loop_tick(daemon.ctx)

        assert daemon.runs == 1
        assert not daemon.trigger.exists()

    @pytest.mark.parametrize("queued_before", [False, True])
    def test_trigger_submitted_during_enable_run_is_kept(self, tmp_path, queued_before):
        daemon = _Daemon(tmp_path, enabled=False)
        if queued_before:
            daemon.trigger.touch()
        daemon.during_first_run = daemon.trigger.touch
        for _ in range(3):
            loop_tick(daemon.ctx)

        assert daemon.runs == 2
        assert not daemon.trigger.exists()


# --- Legacy import -----------------------------------------------------------

HASH_A = "a" * 40
HASH_B = "b" * 40
HASH_C = "c" * 40


def _line(info_hash: str, title: bytes) -> bytes:
    return b"magnet:?xt=urn:btih:" + info_hash.encode() + b"&dn=" + title + b"\n"


def _rows(db_path) -> dict[str, str]:
    with closing(sqlite3.connect(db_path)) as conn:
        return dict(conn.execute("SELECT info_hash, title FROM magnets"))


@pytest.mark.parametrize("date", ["2026-02-31", "2025-02-29", "2026-13-01", "2026-00-10"])
def test_impossible_date_skips_the_whole_file(tmp_path, caplog, date):
    bad = tmp_path / f"magnets_{date}.txt"
    original = _line(HASH_A, b"Private Title A") + _line(HASH_B, b"Private Title B")
    bad.write_bytes(original)
    (tmp_path / "magnets_2024-02-29.txt").write_bytes(_line(HASH_C, b"Leap Day"))
    db = tmp_path / "bind.db"
    caplog.set_level("INFO", logger="migrate")

    summary = migrate(str(tmp_path), str(db))

    assert summary.invalid_dates == 1
    assert summary.invalid_utf8 == 0
    assert not summary.complete
    assert summary.verified == 1
    assert _rows(db) == {HASH_C: "Leap Day"}
    assert bad.read_bytes() == original
    assert any(r.levelno >= logging.WARNING and r.name == "migrate" for r in caplog.records)
    assert bad.name in caplog.text
    assert "Private Title" not in caplog.text
    assert "Migration complete" not in caplog.text


def test_only_impossible_dates_is_incomplete(tmp_path):
    (tmp_path / "magnets_2026-02-31.txt").write_bytes(_line(HASH_A, b"A Title"))
    db = tmp_path / "bind.db"

    assert main(["--magnets-dir", str(tmp_path), "--db-path", str(db)]) == 3
    assert _rows(db) == {}


def test_invalid_utf8_lines_are_rejected_individually(tmp_path, caplog):
    source = tmp_path / "magnets_2026-01-09.txt"
    original = (
        _line(HASH_A, b"First Title")
        + _line(HASH_B, b"Private \xff Title")
        + b"\n"
        + _line(HASH_C, "Caf\u00e9 \ufffd kept".encode()).replace(b"\n", b"\r\n")
        + b"Private noise \xc3\n"
    )
    source.write_bytes(original)
    db = tmp_path / "bind.db"
    caplog.set_level("INFO", logger="migrate")

    summary = migrate(str(tmp_path), str(db))

    assert summary.invalid_utf8 == 2
    assert summary.invalid_dates == 0
    assert not summary.complete
    assert summary.verified == 2
    # A replacement character that was really in the file is valid UTF-8.
    assert _rows(db) == {HASH_A: "First Title", HASH_C: "Caf\u00e9 \ufffd kept"}
    assert source.read_bytes() == original
    assert "magnets_2026-01-09.txt:2" in caplog.text
    assert "magnets_2026-01-09.txt:5" in caplog.text
    for private in ("Private", "First Title", HASH_B, "\\xff", "\ufffd"):
        assert private not in caplog.text


def test_incomplete_import_retries_with_the_same_counts_and_exit_status(tmp_path):
    (tmp_path / "magnets_2026-01-09.txt").write_bytes(
        _line(HASH_A, b"First Title")
        + _line(HASH_B, b"Bad \xff")
        + _line(HASH_A, b"First Title")
        + _line(HASH_C, b"Great+Audiobook")
    )
    (tmp_path / "magnets_2026-02-31.txt").write_bytes(_line(HASH_B, b"Wrong Day"))
    db = tmp_path / "bind.db"

    first = migrate(str(tmp_path), str(db))
    second = migrate(str(tmp_path), str(db))

    for summary in (first, second):
        assert (summary.verified, summary.invalid_utf8, summary.invalid_dates) == (1, 1, 1)
        assert summary.held == ["magnets_2026-01-09.txt:4"]
    assert _rows(db) == {HASH_A: "First Title"}
    assert main(["--magnets-dir", str(tmp_path), "--db-path", str(db)]) == 3


def test_clean_import_exits_zero_and_counts_existing_hashes(tmp_path):
    (tmp_path / "magnets_2026-01-09.txt").write_bytes(_line(HASH_A, b"First Title"))
    db = tmp_path / "bind.db"
    args = ["--magnets-dir", str(tmp_path), "--db-path", str(db)]

    assert main(args) == 0
    assert main(args) == 0
    summary = migrate(str(tmp_path), str(db))
    assert (summary.verified, summary.invalid_utf8, summary.invalid_dates) == (1, 0, 0)


def test_repaired_copy_does_not_replace_an_existing_date_or_title(tmp_path):
    (tmp_path / "magnets_2026-01-09.txt").write_bytes(_line(HASH_A, b"Damaged \xff"))
    (tmp_path / "magnets_2026-01-10.txt").write_bytes(_line(HASH_A, b"Stored title"))
    db = tmp_path / "bind.db"
    assert migrate(str(tmp_path), str(db)).invalid_utf8 == 1

    repaired = tmp_path / "repaired"
    repaired.mkdir()
    (repaired / "magnets_2026-01-09.txt").write_bytes(_line(HASH_A, b"Repaired title"))
    report = migrate(str(repaired), str(db))
    assert report.complete and report.verified == 1
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("SELECT title, collected_date FROM magnets").fetchall()
    assert rows == [("Stored title", "2026-01-10")]


def test_read_error_after_damaged_data_saves_nothing(tmp_path):
    (tmp_path / "magnets_2026-01-09.txt").write_bytes(
        _line(HASH_A, b"First Title") + _line(HASH_B, b"Bad \xff")
    )
    (tmp_path / "magnets_2026-01-10.txt").mkdir()  # reading it raises OSError
    db = tmp_path / "bind.db"

    with pytest.raises(OSError):
        migrate(str(tmp_path), str(db))
    assert _rows(db) == {}


def test_damaged_line_warnings_are_bounded_but_counts_are_exact(tmp_path, caplog):
    source = tmp_path / "magnets_2024-02-29.txt"
    source.write_bytes(b"\xff\n" * 42 + _line(HASH_A, b"Readable"))
    db = tmp_path / "bind.db"

    report = migrate(str(tmp_path), str(db))

    assert report.invalid_utf8 == report.skipped == 42
    assert report.verified == 1 and not report.complete
    assert len(report.damaged_lines) == 20
    assert f"{source.name}:20" in caplog.text
    assert f"{source.name}:21" not in caplog.text
    assert "22 more" in caplog.text
    assert "unrecognized nonblank" not in caplog.text
