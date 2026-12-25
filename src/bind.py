import concurrent.futures
import logging
import logging.handlers
import os
import shutil
import signal
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import click
import schedule
from click.core import ParameterSource

from src.config_manager import ConfigManager, LiveConfig
from src.core.egress_manager import PageGone
from src.core.magnet import generate_magnet
from src.core.scraper import BindScraper, FeedUnavailable
from src.core.storage import SCRAPE_RESULTS, MagnetStore
from src.core.tracker_manager import TrackerManager
from src.security import get_logs_dir, is_setup_complete

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.handlers.RotatingFileHandler(
            os.path.join(get_logs_dir(), "bind.log"),
            maxBytes=10 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        ),
    ],
)
logger = logging.getLogger("BIND")


def check_disk_space(path: str, required_mb: int = 100) -> bool:
    try:
        stat = shutil.disk_usage(path)
        free_mb = stat.free / (1024 * 1024)
        if free_mb < required_mb:
            logger.error(f"Low disk space: {free_mb:.1f}MB free (require {required_mb}MB)")
            return False
        elif free_mb < required_mb * 2:
            logger.warning(f"Disk space getting low: {free_mb:.1f}MB free")
        return True
    except OSError as e:
        logger.error(f"Could not check disk space: {e}")
        return True


@dataclass(frozen=True)
class JobOutcome:
    """What one scrape job did, as recorded in the run history.

    ``result`` is one of the stored values (``SCRAPE_RESULTS``):

    - ``success``: at least one item was saved. With ``failed > 0`` this is a
      partial save (``partial`` is True); the history keeps both counts.
    - ``empty``: the feed was read and nothing was new (no items, only items
      already stored, or besides those only pages the source has removed,
      which ``failed`` counts). A quiet day, not a fault.
    - ``failure``: nothing was saved and something went wrong: the feed could
      not be read or was not a feed, disk space was too low to start, or
      every new item failed. ``reason`` says which.

    A job cut off by its time limit is recorded as ``timeout`` by the daemon.
    """

    result: str
    saved: int = 0
    duplicates: int = 0
    failed: int = 0
    reason: str = ""

    def __post_init__(self) -> None:
        if self.result not in SCRAPE_RESULTS:
            raise ValueError(f"Unknown scrape result: {self.result!r}")

    @property
    def partial(self) -> bool:
        return self.result == "success" and self.failed > 0


def _report(counter: list[int] | None, value: int) -> None:
    """Publish a running count to the daemon thread (read after a timeout)."""
    if counter is not None:
        counter[0] = value


def run_job(
    data_dir: str,
    scraper: BindScraper,
    store: MagnetStore,
    tracker_manager: TrackerManager,
    _saved_counter: list[int] | None = None,
    _failed_counter: list[int] | None = None,
) -> JobOutcome:
    if not check_disk_space(data_dir, required_mb=100):
        logger.error("Insufficient disk space, skipping scrape job")
        return JobOutcome("failure", reason="low disk space")

    logger.info("Checking for new uploads...")
    try:
        books = scraper.get_recent_books(raise_on_error=True)
    except FeedUnavailable as e:
        logger.error(f"Scrape failed: {e}")
        return JobOutcome("failure", reason=f"feed {e.reason}")
    logger.info(f"Found {len(books)} recent books.")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    current_trackers = tracker_manager.get_trackers()

    successful_saves = 0
    failed_saves = 0
    skipped_dupes = 0
    gone_pages = 0

    for book in books:
        try:
            info_hash = scraper.extract_info_hash(book["link"])
        except PageGone:
            logger.warning(f"The source has removed the page of: {book['title']}")
            gone_pages += 1
            failed_saves += 1
            _report(_failed_counter, failed_saves)
            continue
        except Exception as e:
            # One odd page must not keep the entries after it from being read.
            logger.error(f"Could not read the page of '{book['title']}': {e}")
            info_hash = None

        if not info_hash:
            logger.warning(f"Could not extract hash for: {book['title']}")
            failed_saves += 1
            _report(_failed_counter, failed_saves)
            continue

        try:
            if store.has_hash(info_hash):
                logger.debug(f"Skipping duplicate: {book['title']}")
                skipped_dupes += 1
                continue
            saved = store.add_magnet(info_hash, book["title"], today)
            if saved:
                # Log the magnet URI for operator reference
                magnet = generate_magnet(info_hash, book["title"], current_trackers)
                logger.info(f"✓ Saved ({successful_saves + 1}): {book['title'][:50]}...")
                logger.debug(f"  {magnet}")
                successful_saves += 1
                _report(_saved_counter, successful_saves)
            else:
                # Race condition: another process inserted between has_hash and add_magnet
                logger.debug(f"Skipping duplicate (race): {book['title']}")
                skipped_dupes += 1
        except Exception as e:
            logger.error(f"Failed to save '{book['title']}': {e}")
            failed_saves += 1
            _report(_failed_counter, failed_saves)

    counts = f"{successful_saves} saved, {skipped_dupes} duplicates, {failed_saves} failed."
    if successful_saves > 0 and failed_saves > 0:
        outcome = JobOutcome("success", successful_saves, skipped_dupes, failed_saves, "partial")
        logger.warning(f"Job finished with a partial save: {counts}")
    elif successful_saves > 0:
        outcome = JobOutcome("success", successful_saves, skipped_dupes)
        logger.info(f"Job finished: {counts}")
    elif skipped_dupes > 0 and failed_saves == gone_pages > 0:
        outcome = JobOutcome("empty", 0, skipped_dupes, failed_saves, "pages gone")
        logger.info(f"Job finished: No new magnets found. {counts}")
    elif failed_saves > 0:
        reason = "every page is gone" if gone_pages == len(books) else "no new item saved"
        outcome = JobOutcome("failure", 0, skipped_dupes, failed_saves, reason)
        logger.error(f"Job failed: no new item could be saved. {counts}")
    else:
        outcome = JobOutcome("empty", 0, skipped_dupes)
        logger.info(f"Job finished: No new magnets found ({skipped_dupes} duplicates).")
    if failed_saves > 0:
        logger.warning(f"⚠️  {failed_saves} magnets could not be saved - check errors above")
    return outcome


# Accepted SCRAPE_INTERVAL range in minutes. The same bounds as the settings
# validator (ConfigManager.VALIDATORS); a test keeps the two in step. The
# scheduler cannot handle a period of zero or less: it never registers the job.
SCRAPE_INTERVAL_MIN = 15
SCRAPE_INTERVAL_MAX = 1440
DEFAULT_SCRAPE_INTERVAL = int(ConfigManager.DEFAULTS["SCRAPE_INTERVAL"])


def interval_in_range(minutes: int) -> bool:
    return SCRAPE_INTERVAL_MIN <= minutes <= SCRAPE_INTERVAL_MAX


def _interval_problem(minutes: int) -> str:
    return (
        f"SCRAPE_INTERVAL must be between {SCRAPE_INTERVAL_MIN} and "
        f"{SCRAPE_INTERVAL_MAX} minutes, got {minutes}"
    )


def resolve_startup_interval(
    cli_interval: int | None, from_environment: bool, live_config: LiveConfig
) -> tuple[int, int | None]:
    """Pick the interval to schedule at startup, never one outside the range.

    - ``--interval`` on the command line: an out-of-range value is a usage
      error (exit status 2), so nothing is scheduled.
    - ``SCRAPE_INTERVAL`` in the environment, or the value saved in
      config.env: an out-of-range value is logged as an error and the default
      (60 minutes) is used, so a container keeps running.

    Returns ``(interval, rejected)``: ``rejected`` is the out-of-range saved
    value that was replaced, so a reload does not report it again.
    """
    if cli_interval is not None:
        if interval_in_range(cli_interval):
            return cli_interval, None
        if not from_environment:
            raise click.BadParameter(
                f"{_interval_problem(cli_interval)}.", param_hint="'--interval'"
            )
        logger.error(
            "%s (environment variable). Using the default of %d minutes; "
            "set the container variable to a value in range.",
            _interval_problem(cli_interval),
            DEFAULT_SCRAPE_INTERVAL,
        )
        return DEFAULT_SCRAPE_INTERVAL, None

    saved = live_config.get_int("SCRAPE_INTERVAL")
    if interval_in_range(saved):
        return saved, None
    logger.error(
        "%s (in config.env). Using the default of %d minutes until it is "
        "corrected on the Settings page or in the file.",
        _interval_problem(saved),
        DEFAULT_SCRAPE_INTERVAL,
    )
    return DEFAULT_SCRAPE_INTERVAL, saved


@dataclass
class DaemonContext:
    """Mutable state shared between the daemon shell and loop_tick() (TEST-3)."""

    data_dir: str
    interval: int
    live_config: LiveConfig
    run_job: Callable[[], None]
    maybe_beat: Callable[..., None]
    # True iff the scrape job is currently on the scheduler. Reconciled against
    # the live SCRAPING_ENABLED value every tick by sync_scraping_schedule().
    scraping_enabled: bool = False
    # False when the interval was given on the command line or as the
    # SCRAPE_INTERVAL environment variable: that value stays.
    interval_live: bool = False
    # Builds a fresh scraper from the current settings. Returns False when it
    # cannot do so yet (a job is running); the caller retries on the next tick.
    rebuild_scraper: Callable[[], bool] | None = None
    # Scraper settings the current scraper was built from (see SCRAPER_KEYS).
    scraper_sig: tuple[str, ...] | None = None
    # The proxy setting that was last checked (see report_proxy_problem).
    proxy_setting: tuple[str, str] | None = None
    # Last out-of-range SCRAPE_INTERVAL seen in config.env, reported once.
    rejected_interval: int | None = None

    @property
    def trigger_file(self) -> str:
        return os.path.join(self.data_dir, ".trigger")


def cleanup_stale_signal_files(data_dir: str) -> None:
    """Delete control files left over from a previous daemon run (startup only).

    - ``.enable-scraping`` (deprecated sentinel): a stale one — written while
      the daemon was already enabled, hence never consumed — used to re-enable
      scraping on a later restart *against* ``SCRAPING_ENABLED=false`` (ARCH-2).
      The daemon now reads config live and ignores the sentinel at runtime; the
      RSS server still writes it for one release for old daemons (COMPAT).
    - ``.trigger``: one left by a dead daemon caused a startup-run + trigger-run
      double scrape and 409-blocked manual scrapes forever (ARCH-3).
    """
    for name in (".enable-scraping", ".trigger"):
        path = os.path.join(data_dir, name)
        try:
            os.remove(path)
            logger.info("Removed stale %s left by a previous run.", name)
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning("Could not remove stale %s: %s", name, e)


def schedule_scrape_job(ctx: DaemonContext) -> None:
    """Put the scrape job on the scheduler every ``ctx.interval`` minutes.

    The interval is checked again here, so no path can hand the scheduler a
    period it cannot handle: an out-of-range value is replaced by the default.
    """
    if not interval_in_range(ctx.interval):
        logger.error(
            "%s. Scheduling every %d minutes instead.",
            _interval_problem(ctx.interval),
            DEFAULT_SCRAPE_INTERVAL,
        )
        ctx.interval = DEFAULT_SCRAPE_INTERVAL
    schedule.every(ctx.interval).minutes.do(ctx.run_job)


def waiting_for_account(live_config: LiveConfig) -> bool:
    """True while sign-in is on and first-run setup is not finished.

    Nobody has taken charge of such an installation yet, and one that was
    just upgraded may have lost its saved proxy, so it must not contact the
    source site. With sign-in turned off no account is needed.
    """
    return live_config.get_bool("BIND_AUTH_ENABLED") and not is_setup_complete()


def collection_allowed(live_config: LiveConfig) -> bool:
    # The account is looked at first. Setup saves SCRAPING_ENABLED=false
    # before it creates the account, so whoever sees the account also sees that.
    return not waiting_for_account(live_config) and live_config.get_bool("SCRAPING_ENABLED")


def sync_scraping_schedule(ctx: DaemonContext) -> bool:
    """Reconcile the scheduler with the live SCRAPING_ENABLED value (ARCH-2).

    Collection also needs an administrator account (see waiting_for_account).

    Returns True when scraping was just enabled — the caller should run a job
    immediately. On a true→false transition the pending schedule is cleared:
    a running job finishes, no new ones start.
    """
    desired = collection_allowed(ctx.live_config)
    if desired and not ctx.scraping_enabled:
        ctx.scraping_enabled = True
        schedule_scrape_job(ctx)
        logger.info("SCRAPING_ENABLED=true — scrape job scheduled every %dm.", ctx.interval)
        return True
    if not desired and ctx.scraping_enabled:
        ctx.scraping_enabled = False
        schedule.clear()
        logger.info(
            "Collection is switched off — schedule cleared; a running job will "
            "finish, no new ones start."
        )
    return False


# Settings a scraper reads when it is built. A change to any of them makes the
# daemon build a fresh scraper, so the next scrape uses the new values.
SCRAPER_KEYS = (
    "ABB_URL",
    "BIND_PROXY",
    "BIND_PROXIES",
    "CIRCUIT_BREAKER_THRESHOLD",
    "CIRCUIT_BREAKER_COOLDOWN",
)


def scraper_signature(live_config: LiveConfig) -> tuple[str, ...]:
    return tuple(live_config.get(key) for key in SCRAPER_KEYS)


def report_proxy_problem(ctx: DaemonContext) -> None:
    """Log an unusable proxy setting at start and when the setting changes."""
    setting = ctx.live_config.proxy_setting()
    if setting != ctx.proxy_setting:
        ctx.proxy_setting = setting
        problem = ctx.live_config.proxy_problem()
        if problem is not None:
            logger.warning(problem)


def sync_runtime_settings(ctx: DaemonContext) -> None:
    """Apply interval and scraper settings changed while the daemon runs.

    The container has no service manager to restart the daemon, so a change
    saved on the Settings page (or made in config.env) is applied here instead.
    A new interval re-schedules the job, counting from now. New scraper
    settings take effect from the next scrape; a running job keeps the scraper
    it started with.
    """
    if ctx.interval_live:
        interval = ctx.live_config.get_int("SCRAPE_INTERVAL")
        if interval == ctx.interval:
            ctx.rejected_interval = None
        elif not interval_in_range(interval):
            # A hand-edited value outside the range: keep the current
            # schedule, and say so once rather than on every tick.
            if interval != ctx.rejected_interval:
                logger.error(
                    "%s (in config.env). Keeping the current interval of %d minutes.",
                    _interval_problem(interval),
                    ctx.interval,
                )
                ctx.rejected_interval = interval
        else:
            ctx.rejected_interval = None
            logger.info("SCRAPE_INTERVAL changed: %dm -> %dm.", ctx.interval, interval)
            ctx.interval = interval
            if ctx.scraping_enabled:
                schedule.clear()
                schedule_scrape_job(ctx)
            ctx.maybe_beat(force=True)

    if ctx.rebuild_scraper is not None:
        sig = scraper_signature(ctx.live_config)
        if sig != ctx.scraper_sig and ctx.rebuild_scraper():
            ctx.scraper_sig = sig
            logger.info("Scraper settings changed — used from the next scrape.")
            report_proxy_problem(ctx)


def _consume_trigger(ctx: DaemonContext) -> bool:
    """Remove a queued manual trigger. True only if there was one and it is gone."""
    if not os.path.exists(ctx.trigger_file):
        return False
    try:
        os.remove(ctx.trigger_file)
    except OSError as exc:
        logger.warning("Could not consume manual trigger: %s", exc)
        return False
    return True


def loop_tick(ctx: DaemonContext) -> None:
    """One iteration of the daemon main loop, extracted for testability (TEST-3)."""
    sync_runtime_settings(ctx)
    run_now = sync_scraping_schedule(ctx)
    schedule.run_pending()
    # Heartbeat every tick (Wave 5-A); a transition above changes the state
    # reported by _current_state(), which forces an immediate beat — so the UI
    # reflects an enable/disable before any (blocking) job below runs.
    ctx.maybe_beat()
    if run_now:
        # Collection may be on again because a damaged settings file was just
        # repaired. Use the repaired settings, the proxy above all.
        sync_runtime_settings(ctx)
        # The enable run also serves a manual request queued before it. One made
        # while it runs leaves a new trigger file and is handled below.
        if _consume_trigger(ctx):
            logger.info("Manual trigger combined with the run started by enabling scraping.")
        ctx.run_job()
    if _consume_trigger(ctx):
        # Read the setting again: a job above can run for a long time, and
        # scraping may have been switched off meanwhile. The web page refuses a
        # manual run while scraping is off; a trigger left from before is
        # dropped, not run.
        if ctx.scraping_enabled:
            # Apply a disable now so a quick re-enable on the next tick
            # also restores the schedule and starts its initial collection.
            sync_scraping_schedule(ctx)
        if not ctx.scraping_enabled:
            logger.info("Manual trigger ignored: scraping is switched off.")
            return
        logger.info("Manual trigger detected — running job immediately")
        ctx.run_job()


@click.group()
def cli() -> None:
    """Book Indexing Network Daemon (BIND)"""
    pass


@cli.command()
@click.option(
    "--interval",
    envvar="SCRAPE_INTERVAL",
    default=None,
    type=int,
    help=(
        f"Check interval in minutes, {SCRAPE_INTERVAL_MIN} to {SCRAPE_INTERVAL_MAX} "
        "(default: SCRAPE_INTERVAL from env/config.env, else 60). An out-of-range "
        "--interval is an error; an out-of-range SCRAPE_INTERVAL falls back to 60."
    ),
)
@click.option(
    "--db-path",
    envvar="BIND_DB_PATH",
    default="data/bind.db",
    help="Path to SQLite database",
)
def daemon(interval: int | None, db_path: str) -> None:
    """Run in daemon mode to auto-grab new torrents"""
    # Single source of truth for managed config keys (ARCH-2/SEC-2): read live
    # from config.env per loop tick. config.env is NO LONGER seeded into
    # os.environ — only operator-exported variables live there now, and those
    # win permanently (LiveConfig snapshot).
    live_config = LiveConfig()

    # Without --interval the daemon follows SCRAPE_INTERVAL live (see
    # sync_runtime_settings); an explicit --interval stays fixed. The value is
    # range-checked before anything is scheduled (F-D23-5).
    interval_live = interval is None
    source = click.get_current_context().get_parameter_source("interval")
    interval, rejected_interval = resolve_startup_interval(
        interval, source is ParameterSource.ENVIRONMENT, live_config
    )

    logger.info(f"Starting BIND Daemon (Interval: {interval}m)")
    logger.info(f"Database: {db_path}")

    data_dir = os.path.dirname(os.path.abspath(db_path))
    try:
        os.makedirs(data_dir, exist_ok=True)
    except PermissionError:
        logger.critical(f"FATAL: No permission to create directory: {data_dir}")
        sys.exit(1)
    except OSError as e:
        logger.critical(f"FATAL: Cannot create data directory: {e}")
        sys.exit(1)

    try:
        store = MagnetStore(db_path)
    except RuntimeError as e:
        logger.critical(f"FATAL: {e}")
        sys.exit(1)

    # Held in a dict so a settings change can swap in a fresh scraper.
    # The settings it is built from are noted first: a change in between makes
    # the first tick build another one.
    built_from = scraper_signature(live_config)
    scraper_ref = {"scraper": BindScraper(config=live_config)}
    tracker_manager = TrackerManager(data_dir)

    shutdown_requested = {"flag": False}

    def signal_handler(signum: int, frame: Any) -> None:
        signal_name = signal.Signals(signum).name
        logger.info(f"Received {signal_name}, will shutdown after current job completes...")
        shutdown_requested["flag"] = True

    logger.info("Registering signal handlers for graceful shutdown...")
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    _job_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    _last_future: dict[str, Any] = {"future": None}

    def run_job_with_timeout() -> None:
        prev = _last_future["future"]
        if prev is not None and not prev.done():
            logger.warning(
                "⏰ Previous job is still running. "
                "Skipping this scheduled run to prevent queue buildup."
            )
            return
        # Read per job run so a Settings-page change applies without restart.
        job_timeout = live_config.get_int("BIND_JOB_TIMEOUT")
        t0 = time.monotonic()
        run_result = "failure"
        items_new = 0
        items_failed = 0
        # Running counts written by the worker, read here if it is cut off.
        _saved_counter: list[int] = [0]
        _failed_counter: list[int] = [0]
        future = _job_executor.submit(
            run_job,
            data_dir,
            scraper_ref["scraper"],
            store,
            tracker_manager,
            _saved_counter,
            _failed_counter,
        )
        _last_future["future"] = future
        try:
            deadline = t0 + job_timeout
            while True:
                _maybe_beat()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise concurrent.futures.TimeoutError
                try:
                    outcome = future.result(timeout=min(remaining, HEARTBEAT_INTERVAL_S))
                    break
                except concurrent.futures.TimeoutError:
                    if future.done() or time.monotonic() >= deadline:
                        raise
            if not isinstance(outcome, JobOutcome):
                raise TypeError(f"run_job returned {type(outcome).__name__}, not JobOutcome")
            run_result = outcome.result
            items_new = outcome.saved
            items_failed = outcome.failed
        except concurrent.futures.TimeoutError:
            items_new = _saved_counter[0]
            items_failed = _failed_counter[0]
            run_result = "timeout"
            logger.warning(
                f"⏰ Job exceeded {job_timeout}s timeout — "
                f"{items_new} item(s) saved and {items_failed} failed before cutoff. "
                "The next scheduled run will be skipped if this job has not completed."
            )
        except Exception as e:
            # Keep whatever the job saved before it raised.
            items_new = _saved_counter[0]
            items_failed = _failed_counter[0]
            logger.error(f"Job raised unexpected exception: {e}")
        finally:
            try:
                store.record_scrape_run(
                    run_result, items_new, time.monotonic() - t0, items_failed=items_failed
                )
            except sqlite3.Error as exc:
                logger.error(
                    "Could not record scrape history (%s, %d new, %d failed): %s",
                    run_result,
                    items_new,
                    items_failed,
                    exc,
                )

    HEARTBEAT_INTERVAL_S = 30
    _last_beat: dict[str, Any] = {"at": 0.0, "state": None}

    def _current_state() -> str:
        if not ctx.scraping_enabled:
            return "disabled"
        fut = _last_future["future"]
        if fut is not None and not fut.done():
            return "scraping"
        return "idle"

    def _maybe_beat(force: bool = False) -> None:
        """Write a liveness heartbeat, throttled to HEARTBEAT_INTERVAL_S or on state change."""
        state = _current_state()
        now = time.monotonic()
        if force or state != _last_beat["state"] or now - _last_beat["at"] >= HEARTBEAT_INTERVAL_S:
            try:
                store.beat(state, ctx.interval)
            except Exception as e:  # heartbeat is best-effort, never fatal
                logger.debug(f"Heartbeat write failed: {e}")
            _last_beat["at"] = now
            _last_beat["state"] = state

    def _rebuild_scraper() -> bool:
        prev = _last_future["future"]
        if prev is not None and not prev.done():
            return False  # the running job owns the current scraper; retry next tick
        try:
            scraper_ref["scraper"] = BindScraper(config=live_config)
        except Exception as e:
            logger.error("Could not apply new scraper settings (%s); keeping the old ones.", e)
        return True

    ctx = DaemonContext(
        data_dir=data_dir,
        interval=interval,
        live_config=live_config,
        run_job=run_job_with_timeout,
        maybe_beat=_maybe_beat,
        interval_live=interval_live,
        rebuild_scraper=_rebuild_scraper,
        scraper_sig=built_from,
        rejected_interval=rejected_interval,
    )

    # Kill any stale .enable-scraping / .trigger before the first scheduled run
    # (ARCH-2 stale-sentinel re-enable; ARCH-3 restart double-scrape).
    cleanup_stale_signal_files(data_dir)

    report_proxy_problem(ctx)
    run_now = sync_scraping_schedule(ctx)
    _maybe_beat(force=True)  # flip UI status promptly, before the first (blocking) job
    if run_now:
        sync_runtime_settings(ctx)  # as in loop_tick()
        probe_result = scraper_ref["scraper"].probe_target()
        if probe_result in ("unreachable", "wrong_content"):
            logger.warning(
                "Target domain probe returned '%s'. Check ABB_URL config. Current: %s",
                probe_result,
                scraper_ref["scraper"].base_url,
            )
        run_job_with_timeout()
    elif live_config.problem() is not None:
        logger.info("Nothing is collected until the settings file can be read again.")
    elif waiting_for_account(live_config):
        logger.info(
            "Nothing is collected until an administrator account exists. "
            "Finish setup on the web page with the setup code from the container log."
        )
    else:
        logger.info(
            "Scraping is disabled (SCRAPING_ENABLED=false). "
            "Choose Begin Archiving on the dashboard. If disabled by the container, remove the override first."
        )

    logger.info("Daemon running. Press Ctrl+C to stop.")
    while not shutdown_requested["flag"]:  # pragma: no cover — shell only; body is loop_tick()
        loop_tick(ctx)  # pragma: no cover
        time.sleep(1)  # pragma: no cover

    logger.info("Shutdown complete. Daemon stopped cleanly.")
    sys.exit(0)


if __name__ == "__main__":
    cli()
