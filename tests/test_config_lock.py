"""F-D23-1: every settings save is one locked read, merge and replace.

Every wait here is bounded, so a missing or broken lock fails a test instead
of hanging the suite.
"""

import errno
import fcntl
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest
from src import rss_server
from src.config_manager import ConfigLockError, ConfigManager

WAIT_S = 5


def contents(manager):
    return Path(manager.config_path).read_bytes()


@contextmanager
def held_elsewhere(manager):
    """Hold the settings lock through a separate open file, as another worker would."""
    fd = os.open(manager.lock_path, os.O_RDONLY | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def flag_when_waiting(monkeypatch, manager, thread_name):
    """Return an event set when ``thread_name`` finds the lock busy."""
    waiting = threading.Event()
    real_wait = manager._wait_for_lock

    def wait():
        if threading.current_thread().name == thread_name:
            waiting.set()
        real_wait()

    monkeypatch.setattr(manager, "_wait_for_lock", wait)
    return waiting


@pytest.fixture
def manager(tmp_path):
    manager = ConfigManager(str(tmp_path / "config.env"))
    assert manager.write_config({}) == (True, "Configuration saved successfully.")
    return manager


class TestLock:
    def test_lock_file_survives_saves(self, manager):
        lock_inode = os.stat(manager.lock_path).st_ino
        config_inode = os.stat(manager.config_path).st_ino
        assert manager.write_config({"SCRAPE_INTERVAL": "90"})[0]
        # config.env is replaced, the lock file is not, so the lock stays shared.
        assert os.stat(manager.config_path).st_ino != config_inode
        assert os.stat(manager.lock_path).st_ino == lock_inode

    def test_nested_use_in_one_thread_does_not_wait(self, manager):
        twin = ConfigManager(manager.config_path)
        with manager.locked(timeout=0.5), twin.locked(timeout=0.5):
            assert manager.write_config({"SCRAPE_INTERVAL": "90"})[0]
        assert manager.read_config()["SCRAPE_INTERVAL"] == "90"

    def test_lock_is_released_after_an_error(self, manager):
        with pytest.raises(ValueError), manager.locked(timeout=0.5):
            raise ValueError("boom")
        with manager.locked(timeout=0.5):
            pass

    def test_other_thread_times_out_with_a_useful_error(self, manager):
        errors = []

        def other():
            try:
                with ConfigManager(manager.config_path).locked(timeout=0.1):
                    errors.append(None)
            except ConfigLockError as e:
                errors.append(str(e))

        with manager.locked():
            thread = threading.Thread(target=other)
            thread.start()
            thread.join(WAIT_S)
        assert errors and errors[0] is not None
        assert "Another settings change is still being saved" in errors[0]
        assert "Nothing was saved" in errors[0]

    def test_busy_write_changes_nothing(self, manager, monkeypatch):
        monkeypatch.setattr(manager, "LOCK_TIMEOUT_SECONDS", 0.1)
        before = contents(manager)
        with held_elsewhere(manager):
            ok, message = manager.write_config({"SCRAPE_INTERVAL": "90"})
        assert ok is False
        assert "Try again" in message
        assert contents(manager) == before

    def test_unopenable_lock_file_is_reported(self, tmp_path):
        manager = ConfigManager(str(tmp_path / "missing" / "config.env"))
        ok, message = manager.write_config({})
        assert ok is False
        assert "settings lock file" in message

    def test_file_system_without_locks_is_reported(self, manager, monkeypatch):
        real_flock = fcntl.flock

        def no_locks(fd, operation):
            if operation & fcntl.LOCK_EX:
                raise OSError(errno.ENOLCK, "No locks available")
            return real_flock(fd, operation)

        monkeypatch.setattr("src.config_manager.fcntl.flock", no_locks)
        before = contents(manager)
        ok, message = manager.write_config({"SCRAPE_INTERVAL": "90"})
        assert ok is False
        assert "may not support file locks" in message
        assert contents(manager) == before

    def test_save_waits_for_another_process(self, manager, monkeypatch):
        holder = (
            "import fcntl, os, sys\n"
            "fd = os.open(sys.argv[1], os.O_RDONLY | os.O_CREAT)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n"
            "print('held', flush=True)\n"
            "sys.stdin.readline()\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", holder, manager.lock_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout.readline().strip() == "held"
            waiting = flag_when_waiting(monkeypatch, manager, "saver")
            results = []
            saver = threading.Thread(
                target=lambda: results.append(manager.write_config({"SCRAPE_INTERVAL": "90"})),
                name="saver",
            )
            saver.start()
            assert waiting.wait(WAIT_S), "the save did not wait for the other process"
            assert manager.read_config()["SCRAPE_INTERVAL"] == "60"
        finally:
            proc.communicate("\n", timeout=WAIT_S)
        saver.join(WAIT_S)
        assert results == [(True, "Configuration saved successfully.")]
        assert manager.read_config()["SCRAPE_INTERVAL"] == "90"


def _post(flask_app, path, payload=None):
    client = flask_app.test_client()
    with client.session_transaction() as sess:
        sess["csrf_token"] = "t"
    return client.post(path, json=payload, headers={"X-CSRF-Token": "t"})


PASSWORD = "a-long-first-passphrase"
SETUP = {
    "username": "owner",
    "password": PASSWORD,
    "confirm_password": PASSWORD,
    "setup_code": "TEST-CODE-1234",
}

# Each writer: starting file, request, the field it sets.
WRITERS = {
    "settings": ({}, "/api/settings", {"SCRAPE_INTERVAL": "90"}, ("SCRAPE_INTERVAL", "90")),
    "dashboard enable": (
        {"SCRAPING_ENABLED": "false"},
        "/api/scraping/enable",
        None,
        ("SCRAPING_ENABLED", "true"),
    ),
    "setup": ({}, "/api/setup", SETUP, ("SCRAPING_ENABLED", "false")),
}


@pytest.fixture
def app_with_config(flask_app, manager, monkeypatch, tmp_path):
    monkeypatch.setattr(rss_server, "config_manager", manager)
    monkeypatch.setattr(rss_server, "get_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(rss_server, "save_credentials", lambda u, p, ip="": (True, "ok"))
    for key in ("SCRAPE_INTERVAL", "CIRCUIT_BREAKER_THRESHOLD", "SCRAPING_ENABLED"):
        monkeypatch.delitem(rss_server.live_config.env_snapshot, key, raising=False)
    return flask_app


@pytest.mark.parametrize("writer", list(WRITERS))
def test_overlapping_saves_keep_both_changes(app_with_config, manager, monkeypatch, writer):
    """A writer reads, then a settings save of another field starts before it
    writes. Without the lock both read the same file and the last write wins."""
    start, path, payload, (key, value) = WRITERS[writer]
    if writer == "setup":
        monkeypatch.setattr(rss_server, "is_setup_complete", lambda: False)
    assert manager.write_config(start)[0]

    first_writing = threading.Event()
    second_waiting = flag_when_waiting(monkeypatch, manager, "second")
    real_write = manager.write_config

    def gated_write(settings, changed=None):
        if threading.current_thread().name == "first":
            first_writing.set()
            second_waiting.wait(WAIT_S)
        return real_write(settings, changed)

    monkeypatch.setattr(manager, "write_config", gated_write)
    results = {}

    def run(name, path, payload):
        def target():
            results[name] = _post(app_with_config, path, payload)

        thread = threading.Thread(target=target, name=name)
        thread.start()
        return thread

    first = run("first", path, payload)
    assert first_writing.wait(WAIT_S)
    second = run("second", "/api/settings", {"CIRCUIT_BREAKER_THRESHOLD": "5"})
    first.join(WAIT_S * 2)
    second.join(WAIT_S * 2)

    assert second_waiting.is_set(), "the second save did not wait for the first"
    assert results["first"].status_code == 200, results["first"].get_json()
    assert results["second"].status_code == 200, results["second"].get_json()
    saved = manager.read_config()
    assert saved[key] == value
    assert saved["CIRCUIT_BREAKER_THRESHOLD"] == "5"


@pytest.mark.parametrize(
    ("writer", "status", "field"),
    [
        ("settings", 503, "message"),
        ("dashboard enable", 503, "message"),
        ("setup", 500, "error"),
    ],
)
def test_busy_lock_saves_nothing_and_says_so(
    app_with_config, manager, monkeypatch, writer, status, field
):
    """Each writer takes the lock: while another worker holds it, the
    request saves nothing and explains why."""
    start, path, payload, _ = WRITERS[writer]
    if writer == "setup":
        monkeypatch.setattr(rss_server, "is_setup_complete", lambda: False)
    assert manager.write_config(start)[0]
    monkeypatch.setattr(manager, "LOCK_TIMEOUT_SECONDS", 0.1)
    before = contents(manager)
    with held_elsewhere(manager):
        resp = _post(app_with_config, path, payload)
    assert resp.status_code == status
    assert "Another settings change is still being saved" in resp.get_json()[field]
    assert contents(manager) == before


@pytest.mark.parametrize("key", ["BIND_AUTH_ENABLED", "BIND_IP_FILTER"])
def test_protection_change_requires_a_fresh_decision(app_with_config, manager, monkeypatch, key):
    """A save prepared with protection off must respect a later enable."""
    assert manager.write_config({key: "false"})[0]
    monkeypatch.delitem(rss_server.live_config.env_snapshot, key, raising=False)
    monkeypatch.setattr(
        rss_server.live_config,
        "get_bool",
        lambda name: name == key and manager.read_config().get(name) == "true",
    )
    real_locked = manager.locked

    @contextmanager
    def after_enable():
        monkeypatch.setattr(manager, "locked", real_locked)
        assert manager.write_config({key: "true"})[0]
        with real_locked():
            yield

    monkeypatch.setattr(manager, "locked", after_enable)
    result = _post(app_with_config, "/api/settings", {key: "false"})
    assert result.status_code == 409
    assert manager.read_config()[key] == "true"


class TestNetworkFolder:
    """Linux turns a lock on an NFS file into a byte-range lock, which needs a
    file opened for writing. The stand-in refuses what NFS refuses."""

    @pytest.fixture
    def nfs(self, monkeypatch):
        real_flock = fcntl.flock

        def nfs_flock(fd, operation):
            number = fd if isinstance(fd, int) else fd.fileno()
            mode = fcntl.fcntl(number, fcntl.F_GETFL) & os.O_ACCMODE
            if operation & fcntl.LOCK_EX and mode == os.O_RDONLY:
                raise OSError(errno.EBADF, "Bad file descriptor")
            if operation & fcntl.LOCK_SH and mode == os.O_WRONLY:
                raise OSError(errno.EBADF, "Bad file descriptor")
            return real_flock(fd, operation)

        monkeypatch.setattr(fcntl, "flock", nfs_flock)

    def test_settings_can_be_saved(self, tmp_path, nfs):
        manager = ConfigManager(str(tmp_path / "config.env"))
        assert manager.write_config({"SCRAPE_INTERVAL": "90"})[0]
        # The second save opens the lock file that the first one made.
        assert manager.write_config({"SCRAPE_INTERVAL": "120"})[0]
        assert manager.read_config()["SCRAPE_INTERVAL"] == "120"

    def test_a_lock_file_of_another_owner_still_works_on_a_local_disk(self, manager, monkeypatch):
        real_open = os.open

        def not_writable(path, flags, *args, **kwargs):
            if str(path).endswith(".lock") and flags & os.O_ACCMODE != os.O_RDONLY:
                raise PermissionError(errno.EACCES, "Permission denied")
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr("src.config_manager.os.open", not_writable)
        assert manager.write_config({"SCRAPE_INTERVAL": "90"})[0]
