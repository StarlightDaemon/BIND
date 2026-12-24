import concurrent.futures
import contextlib
import logging
import os
import signal
import sqlite3
import threading
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from src.bind import JobOutcome, check_disk_space, cli, run_job
from src.config_manager import LiveConfig


def _make_scraper(books=None, info_hash="aabbccdd" * 5):
    scraper = MagicMock()
    scraper.get_recent_books.return_value = (
        books if books is not None else [{"title": "Test Book", "link": "/audio-books/test/"}]
    )
    scraper.extract_info_hash.return_value = info_hash
    return scraper


def _make_tracker_manager():
    tm = MagicMock()
    tm.get_trackers.return_value = ["udp://tracker.example.com:1337"]
    return tm


class TestCheckDiskSpace:
    def test_returns_true_when_space_is_sufficient(self, tmp_path):
        with patch("shutil.disk_usage") as mock_usage:
            mock_usage.return_value = MagicMock(free=500 * 1024 * 1024)
            assert check_disk_space(str(tmp_path), required_mb=100) is True

    def test_returns_false_when_space_is_low(self, tmp_path):
        with patch("shutil.disk_usage") as mock_usage:
            mock_usage.return_value = MagicMock(free=50 * 1024 * 1024)
            assert check_disk_space(str(tmp_path), required_mb=100) is False

    def test_returns_true_on_oserror(self, tmp_path):
        with patch("shutil.disk_usage", side_effect=OSError("no stat")):
            assert check_disk_space(str(tmp_path)) is True

    def test_logs_warning_when_approaching_limit(self, tmp_path, caplog):
        import logging

        with patch("shutil.disk_usage") as mock_usage:
            mock_usage.return_value = MagicMock(free=150 * 1024 * 1024)
            with caplog.at_level(logging.WARNING, logger="BIND"):
                check_disk_space(str(tmp_path), required_mb=100)
        assert any("getting low" in r.message for r in caplog.records)


class TestRunJob:
    def test_saves_new_magnet_to_store(self, fresh_store):
        scraper = _make_scraper()
        run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())
        assert fresh_store.stats()["total"] == 1

    def test_skips_duplicate_already_in_store(self, fresh_store):
        info_hash = "aabbccdd" * 5
        fresh_store.add_magnet(info_hash, "Test Book", "2024-01-01")
        scraper = _make_scraper(info_hash=info_hash)
        run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())
        assert fresh_store.stats()["total"] == 1

    def test_hash_present_in_store_after_save(self, fresh_store):
        info_hash = "aabbccdd" * 5
        scraper = _make_scraper(info_hash=info_hash)
        run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())
        assert fresh_store.has_hash(info_hash)

    def test_failed_hash_extraction_does_not_write(self, fresh_store):
        scraper = _make_scraper(info_hash=None)
        run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())
        assert fresh_store.stats()["total"] == 0

    def test_empty_book_list_writes_nothing(self, fresh_store):
        scraper = _make_scraper(books=[])
        run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())
        assert fresh_store.stats()["total"] == 0

    def test_returns_early_when_disk_space_low(self, fresh_store):
        scraper = _make_scraper()
        with patch("src.bind.check_disk_space", return_value=False):
            run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())
        scraper.get_recent_books.assert_not_called()

    def test_multiple_books_all_saved(self, fresh_store):
        books = [{"title": "Book A", "link": "/a/"}, {"title": "Book B", "link": "/b/"}]
        hashes = ["aa" * 20, "bb" * 20]
        scraper = MagicMock()
        scraper.get_recent_books.return_value = books
        scraper.extract_info_hash.side_effect = hashes
        run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())
        assert fresh_store.stats()["total"] == 2
        assert fresh_store.has_hash(hashes[0])
        assert fresh_store.has_hash(hashes[1])

    def test_store_exception_does_not_crash_job(self, fresh_store):
        scraper = _make_scraper()
        broken_store = MagicMock()
        broken_store.has_hash.return_value = False
        broken_store.add_magnet.side_effect = Exception("db error")
        broken_store.db_path = fresh_store.db_path
        # Should log error and continue, not raise
        run_job(str(fresh_store.db_path), scraper, broken_store, _make_tracker_manager())


class TestDaemonCommand:
    def test_permission_error_on_makedirs_exits_1(self, tmp_path):
        # Point LiveConfig at an empty tmp config so the cleared environment
        # cannot fall back to the repository's real config.env.
        with patch.dict("os.environ", {}, clear=True):
            os.environ["FLASK_SECRET_KEY"] = "testsecret"
            with (
                patch("src.bind.LiveConfig", lambda: LiveConfig(str(tmp_path / "config.env"))),
                patch("src.bind.BindScraper"),
                patch("src.bind.TrackerManager"),
            ):
                with patch("os.makedirs", side_effect=PermissionError):
                    result = CliRunner().invoke(
                        cli, ["daemon", "--db-path", "/no/permission/bind.db"]
                    )
        assert result.exit_code == 1

    def test_oserror_on_makedirs_exits_1(self, tmp_path):
        with patch.dict("os.environ", {}, clear=True):
            os.environ["FLASK_SECRET_KEY"] = "testsecret"
            with (
                patch("src.bind.LiveConfig", lambda: LiveConfig(str(tmp_path / "config.env"))),
                patch("src.bind.BindScraper"),
                patch("src.bind.TrackerManager"),
            ):
                with patch("os.makedirs", side_effect=OSError("disk full")):
                    result = CliRunner().invoke(cli, ["daemon", "--db-path", "/bad/path/bind.db"])
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# Helpers shared by the new daemon test classes below
# ---------------------------------------------------------------------------


def _make_daemon_mocks(probe_return="ok"):
    """Return (mock_executor, mock_future, mock_scraper, mock_store) for daemon tests."""
    mock_future = MagicMock()
    mock_future.done.return_value = True
    mock_future.result.return_value = JobOutcome("empty")

    mock_executor = MagicMock()
    mock_executor.submit.return_value = mock_future

    mock_scraper = MagicMock()
    mock_scraper.probe_target.return_value = probe_return
    mock_scraper.get_recent_books.return_value = []

    mock_store = MagicMock()
    mock_store.record_scrape_run.return_value = None

    return mock_executor, mock_future, mock_scraper, mock_store


# ---------------------------------------------------------------------------
# New test classes
# ---------------------------------------------------------------------------


class TestRunJobEdgeCases:
    def test_add_magnet_returns_false_counts_as_dupe(self, fresh_store):
        scraper = MagicMock()
        scraper.get_recent_books.return_value = [{"title": "Test Book", "link": "/test/"}]
        scraper.extract_info_hash.return_value = "aabbccdd" * 5

        with patch.object(fresh_store, "add_magnet", return_value=False):
            run_job(str(fresh_store.db_path), scraper, fresh_store, _make_tracker_manager())

        assert fresh_store.stats()["total"] == 0

    def test_saved_counter_is_updated_on_save(self, fresh_store):
        scraper = MagicMock()
        scraper.get_recent_books.return_value = [{"title": "Book A", "link": "/a/"}]
        scraper.extract_info_hash.return_value = "aa" * 20
        counter = [0]
        run_job(
            str(fresh_store.db_path),
            scraper,
            fresh_store,
            _make_tracker_manager(),
            _saved_counter=counter,
        )
        assert counter[0] == 1


class TestDaemonConfigLoading:
    # NOTE (Wave 5-B): the three tests that exercised seeding config.env into
    # os.environ ("Config mismatch", "Loaded N configuration values", and the
    # load-exception warning) were deleted — the daemon no longer seeds the
    # environment; it reads config.env live through LiveConfig (ARCH-2/SEC-2).

    def test_scraping_disabled_logs_waiting_message(self, tmp_path, monkeypatch, caplog):
        # An operator-exported SCRAPING_ENABLED=false is snapshotted by
        # LiveConfig at daemon start and wins over config.env.
        mock_executor, _, mock_scraper, mock_store = _make_daemon_mocks()
        monkeypatch.setenv("SCRAPING_ENABLED", "false")

        with (
            patch("src.bind.MagnetStore", return_value=mock_store),
            patch("src.bind.BindScraper", return_value=mock_scraper),
            patch("src.bind.TrackerManager"),
            patch("concurrent.futures.ThreadPoolExecutor", return_value=mock_executor),
            patch("src.bind.schedule"),
            patch("time.sleep", side_effect=SystemExit(0)),
        ):
            with caplog.at_level(logging.INFO, logger="BIND"):
                CliRunner().invoke(cli, ["daemon", "--db-path", str(tmp_path / "bind.db")])

        assert any("Scraping is disabled" in r.message for r in caplog.records)
        mock_scraper.probe_target.assert_not_called()


class TestDaemonStartupFailures:
    def test_magnet_store_runtime_error_exits_1(self, tmp_path):
        with (
            patch("src.bind.MagnetStore", side_effect=RuntimeError("db locked")),
            patch("src.bind.BindScraper"),
            patch("src.bind.TrackerManager"),
        ):
            result = CliRunner().invoke(cli, ["daemon", "--db-path", str(tmp_path / "bind.db")])

        assert result.exit_code == 1


class TestDaemonSignalRegistration:
    def test_signal_handlers_registered_for_sigterm_and_sigint(self, tmp_path):
        mock_executor, _, mock_scraper, mock_store = _make_daemon_mocks()
        registered = {}

        def capture_signal(signum, handler):
            registered[signum] = handler

        with (
            patch("src.bind.MagnetStore", return_value=mock_store),
            patch("src.bind.BindScraper", return_value=mock_scraper),
            patch("src.bind.TrackerManager"),
            patch("concurrent.futures.ThreadPoolExecutor", return_value=mock_executor),
            patch("src.bind.schedule"),
            patch("signal.signal", side_effect=capture_signal),
            patch("time.sleep", side_effect=SystemExit(0)),
        ):
            CliRunner().invoke(cli, ["daemon", "--db-path", str(tmp_path / "bind.db")])

        assert signal.SIGTERM in registered
        assert signal.SIGINT in registered


class TestDaemonProbeWarning:
    def _run_with_probe(self, tmp_path, probe_return, caplog):
        mock_executor, _, mock_scraper, mock_store = _make_daemon_mocks(probe_return=probe_return)

        with (
            patch("src.bind.MagnetStore", return_value=mock_store),
            patch("src.bind.BindScraper", return_value=mock_scraper),
            patch("src.bind.TrackerManager"),
            patch("concurrent.futures.ThreadPoolExecutor", return_value=mock_executor),
            patch("src.bind.schedule"),
            patch("time.sleep", side_effect=SystemExit(0)),
        ):
            with caplog.at_level(logging.WARNING, logger="BIND"):
                CliRunner().invoke(cli, ["daemon", "--db-path", str(tmp_path / "bind.db")])

    def test_probe_unreachable_logs_warning(self, tmp_path, caplog):
        self._run_with_probe(tmp_path, "unreachable", caplog)
        assert any("unreachable" in r.message for r in caplog.records)

    def test_probe_wrong_content_logs_warning(self, tmp_path, caplog):
        self._run_with_probe(tmp_path, "wrong_content", caplog)
        assert any("wrong_content" in r.message for r in caplog.records)


class TestRunJobWithTimeout:
    def _invoke_capturing_rjwt(self, tmp_path, mock_executor, mock_scraper, mock_store):
        """Run daemon until time.sleep breaks the loop; return captured run_job_with_timeout."""
        captured = {}
        mock_sched = MagicMock()
        mock_sched.every.return_value.minutes.do.side_effect = lambda fn: (
            captured.update({"fn": fn}) or MagicMock()
        )

        with (
            patch("src.bind.MagnetStore", return_value=mock_store),
            patch("src.bind.BindScraper", return_value=mock_scraper),
            patch("src.bind.TrackerManager"),
            patch("concurrent.futures.ThreadPoolExecutor", return_value=mock_executor),
            patch("src.bind.schedule", mock_sched),
            patch("time.sleep", side_effect=SystemExit(0)),
        ):
            CliRunner().invoke(cli, ["daemon", "--db-path", str(tmp_path / "bind.db")])

        return captured.get("fn")

    def test_skips_run_when_previous_job_still_running(self, tmp_path, caplog):
        # First call at line 208 sets _last_future to a future that reports not-done.
        # Second call (via captured rjwt) should log the skip warning.
        future_not_done = MagicMock()
        future_not_done.done.return_value = False
        future_not_done.result.return_value = JobOutcome("empty")

        mock_executor = MagicMock()
        mock_executor.submit.return_value = future_not_done

        mock_scraper = MagicMock()
        mock_scraper.probe_target.return_value = "ok"
        mock_store = MagicMock()
        mock_store.record_scrape_run.return_value = None

        rjwt = self._invoke_capturing_rjwt(tmp_path, mock_executor, mock_scraper, mock_store)
        assert rjwt is not None

        with caplog.at_level(logging.WARNING, logger="BIND"):
            rjwt()

        assert any("Previous job is still running" in r.message for r in caplog.records)

    def test_records_scrape_run_on_timeout(self, tmp_path, caplog):
        future_timeout = MagicMock()
        future_timeout.done.return_value = True

        def _timeout_with_counter(*args, **kwargs):
            # Simulate the worker having saved 3 items (and failed 2) before
            # the timeout fires by writing into the counters submit() receives.
            counter = mock_executor.submit.call_args[0][5]
            counter[0] = 3
            mock_executor.submit.call_args[0][6][0] = 2
            raise concurrent.futures.TimeoutError()

        future_timeout.result.side_effect = _timeout_with_counter

        mock_executor = MagicMock()
        mock_executor.submit.return_value = future_timeout

        mock_scraper = MagicMock()
        mock_scraper.probe_target.return_value = "ok"
        mock_store = MagicMock()
        mock_store.record_scrape_run.return_value = None

        with caplog.at_level(logging.WARNING, logger="BIND"):
            self._invoke_capturing_rjwt(tmp_path, mock_executor, mock_scraper, mock_store)

        assert any("exceeded" in r.message for r in caplog.records)
        mock_store.record_scrape_run.assert_called_with(
            "timeout", 3, pytest.approx(0, abs=5), items_failed=2
        )

    def test_history_write_failure_does_not_stop_next_job(self, tmp_path, caplog):
        import sqlite3

        executor, _, scraper, store = _make_daemon_mocks()
        store.record_scrape_run.side_effect = [sqlite3.OperationalError("busy"), None]
        run = self._invoke_capturing_rjwt(tmp_path, executor, scraper, store)
        assert "Could not record scrape history" in caplog.text
        run()
        assert executor.submit.call_count == store.record_scrape_run.call_count == 2

    def test_records_scrape_run_on_unexpected_exception(self, tmp_path, caplog):
        future_exc = MagicMock()
        future_exc.done.return_value = True
        future_exc.result.side_effect = ValueError("boom")

        mock_executor = MagicMock()
        mock_executor.submit.return_value = future_exc

        mock_scraper = MagicMock()
        mock_scraper.probe_target.return_value = "ok"
        mock_store = MagicMock()
        mock_store.record_scrape_run.return_value = None

        with caplog.at_level(logging.ERROR, logger="BIND"):
            self._invoke_capturing_rjwt(tmp_path, mock_executor, mock_scraper, mock_store)

        assert any("unexpected exception" in r.message for r in caplog.records)


class TestSyncRuntimeSettings:
    """Settings saved while the daemon runs apply without a restart."""

    def _ctx(self, tmp_path, **overrides):
        from src.bind import DaemonContext

        self.cfg = tmp_path / "config.env"
        live = LiveConfig(config_path=str(self.cfg), env={})
        kwargs = {
            "data_dir": str(tmp_path),
            "interval": 60,
            "live_config": live,
            "run_job": MagicMock(),
            "maybe_beat": MagicMock(),
            "interval_live": True,
        }
        kwargs.update(overrides)
        return DaemonContext(**kwargs)

    def test_manual_trigger_runs_when_scraping_is_on(self, tmp_path):
        from src.bind import loop_tick

        ctx = self._ctx(tmp_path, scraping_enabled=True)
        (tmp_path / ".trigger").touch()
        with patch("src.bind.schedule"):
            loop_tick(ctx)
        ctx.run_job.assert_called_once()
        assert not (tmp_path / ".trigger").exists()

    def test_manual_trigger_is_dropped_when_scraping_is_off(self, tmp_path):
        from src.bind import loop_tick

        self.cfg = tmp_path / "config.env"
        self.cfg.write_text("SCRAPING_ENABLED=false\n")
        ctx = self._ctx(tmp_path, scraping_enabled=False)
        self.cfg.write_text("SCRAPING_ENABLED=false\n")
        (tmp_path / ".trigger").touch()
        with patch("src.bind.schedule"):
            loop_tick(ctx)
        ctx.run_job.assert_not_called()
        assert not (tmp_path / ".trigger").exists()

    def test_interval_change_reschedules_enabled_job(self, tmp_path):
        from src.bind import sync_runtime_settings

        ctx = self._ctx(tmp_path, scraping_enabled=True)
        self.cfg.write_text("SCRAPE_INTERVAL=30\n")
        with patch("src.bind.schedule") as sched:
            sync_runtime_settings(ctx)
        assert ctx.interval == 30
        sched.clear.assert_called_once()
        sched.every.assert_called_once_with(30)
        sched.every.return_value.minutes.do.assert_called_once_with(ctx.run_job)
        ctx.maybe_beat.assert_called_once_with(force=True)

    def test_interval_change_while_disabled_schedules_nothing(self, tmp_path):
        from src.bind import sync_runtime_settings

        ctx = self._ctx(tmp_path, scraping_enabled=False)
        self.cfg.write_text("SCRAPE_INTERVAL=30\n")
        with patch("src.bind.schedule") as sched:
            sync_runtime_settings(ctx)
        assert ctx.interval == 30
        sched.clear.assert_not_called()
        sched.every.assert_not_called()

    def test_unchanged_interval_does_nothing(self, tmp_path):
        from src.bind import sync_runtime_settings

        ctx = self._ctx(tmp_path, scraping_enabled=True)
        with patch("src.bind.schedule") as sched:
            sync_runtime_settings(ctx)
        assert ctx.interval == 60
        sched.clear.assert_not_called()
        ctx.maybe_beat.assert_not_called()

    def test_command_line_interval_is_not_overridden(self, tmp_path):
        from src.bind import sync_runtime_settings

        ctx = self._ctx(tmp_path, scraping_enabled=True, interval_live=False)
        self.cfg.write_text("SCRAPE_INTERVAL=30\n")
        with patch("src.bind.schedule") as sched:
            sync_runtime_settings(ctx)
        assert ctx.interval == 60
        sched.clear.assert_not_called()

    def test_interval_below_one_minute_is_ignored(self, tmp_path):
        from src.bind import sync_runtime_settings

        ctx = self._ctx(tmp_path, scraping_enabled=True)
        self.cfg.write_text("SCRAPE_INTERVAL=0\n")
        with patch("src.bind.schedule") as sched:
            sync_runtime_settings(ctx)
        assert ctx.interval == 60
        sched.clear.assert_not_called()

    def test_scraper_setting_change_rebuilds_once(self, tmp_path):
        from src.bind import scraper_signature, sync_runtime_settings

        rebuild = MagicMock(return_value=True)
        ctx = self._ctx(tmp_path, rebuild_scraper=rebuild)
        ctx.scraper_sig = scraper_signature(ctx.live_config)

        sync_runtime_settings(ctx)
        rebuild.assert_not_called()

        self.cfg.write_text("ABB_URL=http://new.example\n")
        sync_runtime_settings(ctx)
        sync_runtime_settings(ctx)
        rebuild.assert_called_once()
        assert ctx.scraper_sig == scraper_signature(ctx.live_config)
        assert "http://new.example" in ctx.scraper_sig

    def test_rebuild_is_retried_while_a_job_runs(self, tmp_path):
        from src.bind import scraper_signature, sync_runtime_settings

        rebuild = MagicMock(side_effect=[False, True])
        ctx = self._ctx(tmp_path, rebuild_scraper=rebuild)
        old_sig = scraper_signature(ctx.live_config)
        ctx.scraper_sig = old_sig
        self.cfg.write_text("BIND_PROXY=socks5://proxy.example:1080\n")

        sync_runtime_settings(ctx)
        assert ctx.scraper_sig == old_sig  # not applied yet
        sync_runtime_settings(ctx)
        assert ctx.scraper_sig != old_sig
        assert rebuild.call_count == 2


class TestDaemonRebuildsScraper:
    """The daemon swaps in a fresh scraper, but never under a running job."""

    def _run(self, tmp_path, mock_executor, scrapers, mock_store):
        captured = {}

        def capture_tick(ctx):
            captured["ctx"] = ctx

        with (
            patch("src.bind.MagnetStore", return_value=mock_store),
            patch("src.bind.BindScraper", side_effect=scrapers),
            patch("src.bind.TrackerManager"),
            patch("concurrent.futures.ThreadPoolExecutor", return_value=mock_executor),
            patch("src.bind.schedule"),
            patch("src.bind.loop_tick", side_effect=capture_tick),
            patch("time.sleep", side_effect=SystemExit(0)),
        ):
            CliRunner().invoke(cli, ["daemon", "--db-path", str(tmp_path / "bind.db")])
        return captured["ctx"]

    def test_idle_daemon_builds_a_new_scraper_for_the_next_job(self, tmp_path):
        mock_executor, _, first, mock_store = _make_daemon_mocks()
        second = MagicMock()
        ctx = self._run(tmp_path, mock_executor, [first], mock_store)
        assert ctx.interval_live is True
        with patch("src.bind.BindScraper", return_value=second):
            assert ctx.rebuild_scraper() is True
        ctx.run_job()
        assert mock_executor.submit.call_args.args[2] is second

    def test_running_job_defers_the_rebuild(self, tmp_path):
        mock_executor, mock_future, first, mock_store = _make_daemon_mocks()
        mock_future.done.return_value = False
        ctx = self._run(tmp_path, mock_executor, [first], mock_store)
        with patch("src.bind.BindScraper") as scraper_cls:
            assert ctx.rebuild_scraper() is False
        scraper_cls.assert_not_called()

    def test_failed_rebuild_keeps_the_old_scraper(self, tmp_path, caplog):
        mock_executor, _, first, mock_store = _make_daemon_mocks()
        ctx = self._run(tmp_path, mock_executor, [first], mock_store)
        with (
            patch("src.bind.BindScraper", side_effect=ValueError("bad url")),
            caplog.at_level(logging.ERROR, logger="BIND"),
        ):
            assert ctx.rebuild_scraper() is True
        assert any("keeping the old ones" in r.message for r in caplog.records)
        ctx.run_job()
        assert mock_executor.submit.call_args.args[2] is first

    def test_explicit_interval_is_fixed(self, tmp_path):
        mock_executor, _, first, mock_store = _make_daemon_mocks()
        captured = {}
        with (
            patch("src.bind.MagnetStore", return_value=mock_store),
            patch("src.bind.BindScraper", return_value=first),
            patch("src.bind.TrackerManager"),
            patch("concurrent.futures.ThreadPoolExecutor", return_value=mock_executor),
            patch("src.bind.schedule"),
            patch("src.bind.loop_tick", side_effect=lambda ctx: captured.update(ctx=ctx)),
            patch("time.sleep", side_effect=SystemExit(0)),
        ):
            CliRunner().invoke(
                cli, ["daemon", "--interval", "45", "--db-path", str(tmp_path / "bind.db")]
            )
        assert captured["ctx"].interval == 45
        assert captured["ctx"].interval_live is False


# ---------------------------------------------------------------------------
# F-D23-4: failed, empty and partial scrape outcomes
# ---------------------------------------------------------------------------

SOURCE = "https://source.example"
RSS_URL = f"{SOURCE}/rss"
HASH_A, HASH_B, HASH_C = "aa" * 20, "bb" * 20, "cc" * 20


def _feed(*links):
    items = "".join(
        f"<item><title>Book {i}</title><link>{link}</link></item>" for i, link in enumerate(links)
    )
    return f'<?xml version="1.0"?><rss version="2.0"><channel>{items}</channel></rss>'


def _detail(info_hash):
    return f"<html><table><tr><td>Info Hash:</td><td>{info_hash}</td></tr></table></html>"


def _pages(*items):
    """A feed with one item per (path, hash) pair, plus each item's detail page."""
    pages = {RSS_URL: _feed(*(path for path, _ in items))}
    pages.update({f"{SOURCE}{path}": _detail(info_hash) for path, info_hash in items})
    return pages


def _source_scraper(pages):
    """A real BindScraper whose network is ``pages`` (URL -> body; missing = no response)."""
    from src.core.scraper import BindScraper

    scraper = BindScraper(egress_manager=MagicMock())
    scraper.base_url = SOURCE
    scraper._get_page = pages.get
    scraper.probe_target = lambda: "reachable"
    return scraper


# Three feed items: A is new, B is already stored, C's detail page has no response.
MIXED_PAGES = {
    RSS_URL: _feed("/a/", "/b/", "/c/"),
    f"{SOURCE}/a/": _detail(HASH_A),
    f"{SOURCE}/b/": _detail(HASH_B),
}


class TestJobOutcomes:
    """run_job tells a failure from a quiet day and makes partial saves explicit."""

    def _run(self, store, pages, *, disk_ok=True):
        saved, failed = [0], [0]
        with patch("src.bind.check_disk_space", return_value=disk_ok):
            outcome = run_job(
                str(store.db_path),
                _source_scraper(pages),
                store,
                _make_tracker_manager(),
                saved,
                failed,
            )
        # The running counts the daemon reads after a timeout match the result.
        assert (saved[0], failed[0]) == (outcome.saved, outcome.failed)
        return outcome

    def test_no_feed_response_is_a_failure(self, fresh_store):
        outcome = self._run(fresh_store, {})
        assert (outcome.result, outcome.reason) == ("failure", "feed unavailable")

    def test_malformed_feed_is_a_failure(self, fresh_store):
        outcome = self._run(fresh_store, {RSS_URL: "<html><body>Maintenance</body></html>"})
        assert (outcome.result, outcome.reason) == ("failure", "feed malformed")

    def test_valid_empty_feed_is_empty(self, fresh_store):
        outcome = self._run(fresh_store, {RSS_URL: _feed()})
        assert outcome == JobOutcome("empty")

    def test_low_disk_space_is_a_failure(self, fresh_store):
        pages = MagicMock()
        with patch("src.bind.check_disk_space", return_value=False):
            outcome = run_job(
                str(fresh_store.db_path),
                _source_scraper(pages),
                fresh_store,
                _make_tracker_manager(),
            )
        assert (outcome.result, outcome.reason) == ("failure", "low disk space")
        pages.get.assert_not_called()  # the source is not contacted

    def test_every_insert_failing_is_a_failure(self, fresh_store):
        pages = _pages(("/a/", HASH_A), ("/b/", HASH_B))
        with patch.object(
            fresh_store, "add_magnet", side_effect=sqlite3.OperationalError("disk I/O error")
        ):
            outcome = self._run(fresh_store, pages)
        assert (outcome.result, outcome.saved, outcome.failed) == ("failure", 0, 2)
        assert outcome.reason == "no new item saved"

    def test_unreadable_store_counts_items_as_failed(self, fresh_store):
        pages = {RSS_URL: _feed("/a/"), f"{SOURCE}/a/": _detail(HASH_A)}
        with patch.object(fresh_store, "has_hash", side_effect=sqlite3.DatabaseError("corrupt")):
            outcome = self._run(fresh_store, pages)
        assert (outcome.result, outcome.failed) == ("failure", 1)

    def test_only_duplicates_is_empty_with_count(self, fresh_store):
        fresh_store.add_magnet(HASH_A, "Book 0", "2024-01-01")
        fresh_store.add_magnet(HASH_B, "Book 1", "2024-01-01")
        outcome = self._run(fresh_store, _pages(("/a/", HASH_A), ("/b/", HASH_B)))
        assert outcome == JobOutcome("empty", saved=0, duplicates=2, failed=0)
        assert fresh_store.stats()["total"] == 2

    def test_only_unreadable_detail_pages_is_a_failure(self, fresh_store):
        outcome = self._run(fresh_store, {RSS_URL: _feed("/a/")})
        assert (outcome.result, outcome.saved, outcome.failed) == ("failure", 0, 1)

    def test_mixed_run_is_an_explicit_partial_save(self, fresh_store):
        fresh_store.add_magnet(HASH_B, "Book 1", "2024-01-01")
        outcome = self._run(fresh_store, MIXED_PAGES)
        assert outcome == JobOutcome("success", 1, 1, 1, "partial")
        assert outcome.partial is True
        assert fresh_store.has_hash(HASH_A)
        assert not fresh_store.has_hash(HASH_C)

    def test_clean_success_is_not_partial(self, fresh_store):
        pages = {RSS_URL: _feed("/a/"), f"{SOURCE}/a/": _detail(HASH_A)}
        outcome = self._run(fresh_store, pages)
        assert outcome == JobOutcome("success", 1, 0, 0)
        assert outcome.partial is False

    def test_outcome_rejects_values_the_history_cannot_store(self):
        with pytest.raises(ValueError, match="Unknown scrape result"):
            JobOutcome("partial")

    def test_partial_save_is_logged_as_a_warning(self, fresh_store, caplog):
        fresh_store.add_magnet(HASH_B, "Book 1", "2024-01-01")
        with caplog.at_level(logging.WARNING, logger="BIND"):
            self._run(fresh_store, MIXED_PAGES)
        assert "partial save: 1 saved, 1 duplicates, 1 failed." in caplog.text


class TestRunHistory:
    """End to end: the daemon's first run lands in the history with its counts.

    A real store and worker thread; the source is a stub (no network).
    """

    def _first_run(self, tmp_path, pages, *, disk_ok=True, seed=(), failing_inserts=False):
        from src.core.storage import MagnetStore

        db = str(tmp_path / "bind.db")
        if seed:
            store = MagnetStore(db)
            for info_hash in seed:
                store.add_magnet(info_hash, "Seeded", "2024-01-01")
            store.close()

        cfg = str(tmp_path / "config.env")
        patches = [
            patch("src.bind.LiveConfig", lambda: LiveConfig(cfg, env={})),
            patch("src.bind.BindScraper", return_value=_source_scraper(pages)),
            patch("src.bind.TrackerManager", return_value=_make_tracker_manager()),
            patch("src.bind.check_disk_space", return_value=disk_ok),
            patch("src.bind.schedule"),
            patch("signal.signal"),
            patch("time.sleep", side_effect=SystemExit(0)),
        ]
        if failing_inserts:
            failure = sqlite3.OperationalError("disk I/O error")
            patches.append(patch("src.core.storage.MagnetStore.add_magnet", side_effect=failure))
        with contextlib.ExitStack() as stack:
            # The simulated daemon exits via SystemExit inside the same
            # interpreter. Close its real connection before reopening the DB.
            running_store = stack.enter_context(contextlib.closing(MagnetStore(db)))
            stack.enter_context(patch("src.bind.MagnetStore", return_value=running_store))
            for active in patches:
                stack.enter_context(active)
            result = CliRunner().invoke(cli, ["daemon", "--db-path", db])
        assert result.exit_code == 0, result.output

        store = MagnetStore(db)
        try:
            rows = [tuple(r) for r in store.scrape_runs()]
            total = store.stats()["total"]
        finally:
            store.close()
        assert len(rows) == 1
        _, result_value, items_new, duration, items_failed = rows[0]
        assert duration >= 0
        return (result_value, items_new, items_failed), total

    def test_success_control(self, tmp_path):
        pages = {RSS_URL: _feed("/a/"), f"{SOURCE}/a/": _detail(HASH_A)}
        assert self._first_run(tmp_path, pages) == (("success", 1, 0), 1)

    def test_no_feed_response(self, tmp_path):
        assert self._first_run(tmp_path, {}) == (("failure", 0, 0), 0)

    def test_malformed_feed(self, tmp_path):
        assert self._first_run(tmp_path, {RSS_URL: "not a feed"}) == (("failure", 0, 0), 0)

    def test_valid_empty_feed(self, tmp_path):
        assert self._first_run(tmp_path, {RSS_URL: _feed()}) == (("empty", 0, 0), 0)

    def test_low_disk_space(self, tmp_path):
        pages = {RSS_URL: _feed("/a/"), f"{SOURCE}/a/": _detail(HASH_A)}
        assert self._first_run(tmp_path, pages, disk_ok=False) == (("failure", 0, 0), 0)

    def test_all_writes_fail(self, tmp_path):
        pages = _pages(("/a/", HASH_A), ("/b/", HASH_B))
        assert self._first_run(tmp_path, pages, failing_inserts=True) == (("failure", 0, 2), 0)

    def test_duplicates_only(self, tmp_path):
        pages = {RSS_URL: _feed("/a/"), f"{SOURCE}/a/": _detail(HASH_A)}
        assert self._first_run(tmp_path, pages, seed=[HASH_A]) == (("empty", 0, 0), 1)

    def test_mixed_partial_save(self, tmp_path):
        assert self._first_run(tmp_path, MIXED_PAGES, seed=[HASH_B]) == (("success", 1, 1), 2)


class TestWorkerKeepsCounts:
    """A job that times out or raises keeps what it saved and failed so far."""

    def _invoke_capturing_rjwt(self, *args):
        return TestRunJobWithTimeout()._invoke_capturing_rjwt(*args)

    def _executor_with(self, result_side_effect):
        future = MagicMock()
        future.done.return_value = True
        executor = MagicMock()
        executor.submit.return_value = future

        def side_effect(*args, **kwargs):
            saved, failed = executor.submit.call_args.args[5:7]
            saved[0], failed[0] = 2, 1
            return result_side_effect()

        future.result.side_effect = side_effect
        return executor

    def _store_and_scraper(self):
        _, _, scraper, store = _make_daemon_mocks()
        return scraper, store

    def test_unexpected_exception_keeps_counts(self, tmp_path):
        def boom():
            raise RuntimeError("worker crashed")

        scraper, store = self._store_and_scraper()
        self._invoke_capturing_rjwt(tmp_path, self._executor_with(boom), scraper, store)
        store.record_scrape_run.assert_called_with(
            "failure", 2, pytest.approx(0, abs=5), items_failed=1
        )

    def test_timeout_keeps_saved_and_failed_counts(self, tmp_path):
        def cut_off():
            raise concurrent.futures.TimeoutError()

        scraper, store = self._store_and_scraper()
        self._invoke_capturing_rjwt(tmp_path, self._executor_with(cut_off), scraper, store)
        store.record_scrape_run.assert_called_with(
            "timeout", 2, pytest.approx(0, abs=5), items_failed=1
        )

    def test_outcome_counts_are_recorded(self, tmp_path):
        scraper, store = self._store_and_scraper()
        executor = self._executor_with(lambda: JobOutcome("success", 2, 0, 1, "partial"))
        self._invoke_capturing_rjwt(tmp_path, executor, scraper, store)
        store.record_scrape_run.assert_called_with(
            "success", 2, pytest.approx(0, abs=5), items_failed=1
        )

    def test_a_result_that_is_not_an_outcome_is_a_failure(self, tmp_path, caplog):
        scraper, store = self._store_and_scraper()
        executor = self._executor_with(lambda: 5)
        with caplog.at_level(logging.ERROR, logger="BIND"):
            self._invoke_capturing_rjwt(tmp_path, executor, scraper, store)
        assert "not JobOutcome" in caplog.text
        store.record_scrape_run.assert_called_with(
            "failure", 2, pytest.approx(0, abs=5), items_failed=1
        )


# ---------------------------------------------------------------------------
# F-D23-5: SCRAPE_INTERVAL range at startup and on reload, with bounded waits
# ---------------------------------------------------------------------------

WATCHDOG_S = 10.0


def _bounded(fn, timeout=WATCHDOG_S):
    """Run ``fn`` in a thread; fail (rather than hang) if it does not return."""
    outcome = {}

    def target():
        try:
            outcome["value"] = fn()
        except BaseException as exc:  # re-raised in the test thread
            outcome["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    assert not thread.is_alive(), f"did not return within {timeout}s: scheduling hung"
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


@pytest.fixture
def real_schedule():
    """The real schedule library, cleared before and after the test."""
    import schedule

    schedule.clear()
    yield schedule
    schedule.clear()


def _start_daemon(tmp_path, args=(), config_text=None):
    """Start the daemon CLI with the real scheduler, up to its first loop tick.

    Returns (click result, DaemonContext or None). The source, store and
    worker are mocks; nothing leaves the machine.
    """
    executor, _, scraper, store = _make_daemon_mocks()
    cfg = tmp_path / "config.env"
    if config_text is not None:
        cfg.write_text(config_text)
    argv = ["daemon", *args, "--db-path", str(tmp_path / "bind.db")]
    captured = {}
    with (
        patch("src.bind.LiveConfig", lambda: LiveConfig(str(cfg), env={})),
        patch("src.bind.MagnetStore", return_value=store),
        patch("src.bind.BindScraper", return_value=scraper),
        patch("src.bind.TrackerManager"),
        patch("concurrent.futures.ThreadPoolExecutor", return_value=executor),
        patch("src.bind.loop_tick", side_effect=lambda ctx: captured.update(ctx=ctx)),
        patch("signal.signal"),
        patch("time.sleep", side_effect=SystemExit(0)),
    ):
        result = _bounded(lambda: CliRunner().invoke(cli, argv))
    return result, captured.get("ctx")


def _scheduled_minutes(schedule_module):
    return [(job.interval, job.unit) for job in schedule_module.get_jobs()]


class TestIntervalRange:
    def test_range_matches_the_settings_validator(self):
        from src.bind import DEFAULT_SCRAPE_INTERVAL, SCRAPE_INTERVAL_MAX, SCRAPE_INTERVAL_MIN
        from src.config_manager import ConfigManager

        assert ConfigManager.VALIDATORS["SCRAPE_INTERVAL"] == (
            SCRAPE_INTERVAL_MIN,
            SCRAPE_INTERVAL_MAX,
        )
        assert SCRAPE_INTERVAL_MIN <= DEFAULT_SCRAPE_INTERVAL <= SCRAPE_INTERVAL_MAX

    @pytest.mark.parametrize(
        ("minutes", "ok"),
        [(-1, False), (0, False), (14, False), (15, True), (1440, True), (1441, False)],
    )
    def test_interval_in_range(self, minutes, ok):
        from src.bind import interval_in_range

        assert interval_in_range(minutes) is ok


class TestStartupInterval:
    """Command line, environment and config.env are checked before scheduling."""

    @pytest.mark.parametrize("value", ["0", "-1", "14", "1441"])
    def test_out_of_range_command_line_is_an_error(self, tmp_path, real_schedule, value):
        result, ctx = _start_daemon(tmp_path, ["--interval", value])
        assert result.exit_code == 2
        assert "between 15 and 1440 minutes" in result.output
        assert ctx is None
        assert real_schedule.get_jobs() == []

    @pytest.mark.parametrize("value", [15, 1440])
    def test_command_line_bounds_are_accepted(self, tmp_path, real_schedule, value):
        result, ctx = _start_daemon(tmp_path, ["--interval", str(value)])
        assert result.exit_code == 0, result.output
        assert ctx.interval == value
        assert _scheduled_minutes(real_schedule) == [(value, "minutes")]

    @pytest.mark.parametrize("value", ["0", "-1", "5000"])
    def test_out_of_range_environment_falls_back_to_default(
        self, tmp_path, real_schedule, monkeypatch, caplog, value
    ):
        monkeypatch.setenv("SCRAPE_INTERVAL", value)
        with caplog.at_level(logging.ERROR, logger="BIND"):
            result, ctx = _start_daemon(tmp_path)
        assert result.exit_code == 0, result.output
        assert ctx.interval == 60
        assert ctx.interval_live is False  # the environment value stays pinned
        assert _scheduled_minutes(real_schedule) == [(60, "minutes")]
        assert f"got {value} (environment variable)" in caplog.text

    def test_in_range_environment_is_used(self, tmp_path, real_schedule, monkeypatch):
        monkeypatch.setenv("SCRAPE_INTERVAL", "20")
        result, ctx = _start_daemon(tmp_path)
        assert result.exit_code == 0, result.output
        assert ctx.interval == 20
        assert _scheduled_minutes(real_schedule) == [(20, "minutes")]

    @pytest.mark.parametrize("value", ["0", "-1", "14", "1441"])
    def test_out_of_range_config_file_falls_back_to_default(
        self, tmp_path, real_schedule, monkeypatch, caplog, value
    ):
        monkeypatch.delenv("SCRAPE_INTERVAL", raising=False)
        with caplog.at_level(logging.ERROR, logger="BIND"):
            result, ctx = _start_daemon(tmp_path, config_text=f"SCRAPE_INTERVAL={value}\n")
        assert result.exit_code == 0, result.output
        assert ctx.interval == 60
        assert ctx.interval_live is True
        assert ctx.rejected_interval == int(value)
        assert _scheduled_minutes(real_schedule) == [(60, "minutes")]
        assert f"got {value} (in config.env)" in caplog.text

    def test_in_range_config_file_is_used(self, tmp_path, real_schedule, monkeypatch):
        monkeypatch.delenv("SCRAPE_INTERVAL", raising=False)
        result, ctx = _start_daemon(tmp_path, config_text="SCRAPE_INTERVAL=30\n")
        assert result.exit_code == 0, result.output
        assert (ctx.interval, ctx.rejected_interval) == (30, None)
        assert _scheduled_minutes(real_schedule) == [(30, "minutes")]

    def test_resolve_reports_each_source(self, tmp_path):
        import click
        from src.bind import resolve_startup_interval

        cfg = tmp_path / "config.env"
        live = LiveConfig(str(cfg), env={})
        assert resolve_startup_interval(45, False, live) == (45, None)
        assert resolve_startup_interval(45, True, live) == (45, None)
        assert resolve_startup_interval(0, True, live) == (60, None)
        with pytest.raises(click.BadParameter):
            resolve_startup_interval(0, False, live)
        assert resolve_startup_interval(None, False, live) == (60, None)
        cfg.write_text("SCRAPE_INTERVAL=-5\n")
        assert resolve_startup_interval(None, False, live) == (60, -5)
        cfg.write_text("SCRAPE_INTERVAL=often\n")  # not a number: the default
        assert resolve_startup_interval(None, False, live) == (60, None)


class TestReloadInterval:
    """A saved interval outside the range never reaches the scheduler."""

    def _ctx(self, tmp_path, real_schedule):
        from src.bind import DaemonContext, schedule_scrape_job

        self.cfg = tmp_path / "config.env"
        ctx = DaemonContext(
            data_dir=str(tmp_path),
            interval=60,
            live_config=LiveConfig(config_path=str(self.cfg), env={}),
            run_job=MagicMock(),
            maybe_beat=MagicMock(),
            scraping_enabled=True,
            interval_live=True,
        )
        schedule_scrape_job(ctx)
        return ctx

    def test_out_of_range_reload_keeps_schedule_and_logs_once(
        self, tmp_path, real_schedule, caplog
    ):
        from src.bind import sync_runtime_settings

        ctx = self._ctx(tmp_path, real_schedule)
        with caplog.at_level(logging.ERROR, logger="BIND"):
            for value in ("0", "-1", "1441"):
                self.cfg.write_text(f"SCRAPE_INTERVAL={value}\n")
                for _ in range(3):  # several ticks
                    _bounded(lambda: sync_runtime_settings(ctx))
                assert ctx.interval == 60
                assert _scheduled_minutes(real_schedule) == [(60, "minutes")]
                assert caplog.text.count(f"got {value} (in config.env)") == 1
        ctx.maybe_beat.assert_not_called()

    def test_valid_value_after_a_rejected_one_applies(self, tmp_path, real_schedule):
        from src.bind import sync_runtime_settings

        ctx = self._ctx(tmp_path, real_schedule)
        self.cfg.write_text("SCRAPE_INTERVAL=0\n")
        _bounded(lambda: sync_runtime_settings(ctx))
        assert ctx.rejected_interval == 0
        self.cfg.write_text("SCRAPE_INTERVAL=1440\n")
        _bounded(lambda: sync_runtime_settings(ctx))
        assert (ctx.interval, ctx.rejected_interval) == (1440, None)
        assert _scheduled_minutes(real_schedule) == [(1440, "minutes")]
        ctx.maybe_beat.assert_called_once_with(force=True)

    def test_enabling_with_a_bad_interval_schedules_the_default(
        self, tmp_path, real_schedule, caplog
    ):
        from src.bind import DaemonContext, sync_scraping_schedule

        ctx = DaemonContext(
            data_dir=str(tmp_path),
            interval=0,
            live_config=LiveConfig(config_path=str(tmp_path / "config.env"), env={}),
            run_job=MagicMock(),
            maybe_beat=MagicMock(),
        )
        with caplog.at_level(logging.ERROR, logger="BIND"):
            assert _bounded(lambda: sync_scraping_schedule(ctx)) is True
        assert ctx.interval == 60
        assert _scheduled_minutes(real_schedule) == [(60, "minutes")]
        assert "Scheduling every 60 minutes instead" in caplog.text
