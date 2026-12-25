"""First-run setup needs the code from the log, and nothing is collected before it."""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from src import bind, rss_server, security, setup_code
from src.bind import DaemonContext, loop_tick
from src.config_manager import ConfigManager, LiveConfig
from src.core.storage import MagnetStore
from tests.source_site import source_site

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "a-long-first-passphrase"
CODE = "ABCD-EFGH-JKMN"
CODE_LINE = re.compile(r"Setup code: ([0-9A-Z]{4}-[0-9A-Z]{4}-[0-9A-Z]{4})$", re.MULTILINE)


@pytest.fixture
def install(tmp_path, client, monkeypatch):
    """A running web server on a data folder without an account; its code is CODE."""
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(tmp_path / "credentials.json"))
    monkeypatch.setattr(security, "get_security_log_path", lambda: str(tmp_path / "security.log"))
    monkeypatch.setattr(rss_server, "is_setup_complete", security.is_setup_complete)
    path = str(tmp_path / "config.env")
    monkeypatch.setattr(rss_server, "config_manager", ConfigManager(path))
    monkeypatch.setattr(rss_server, "live_config", LiveConfig(path, env={}))
    monkeypatch.setenv(setup_code.HASH_VARIABLE, setup_code.code_hash(CODE))
    return tmp_path


def post_setup(client, code=CODE, *, address="192.168.1.20", **changes):
    where = {"REMOTE_ADDR": address}
    token = client.get("/api/csrf-token", environ_base=where).get_json()["csrf_token"]
    body = {"username": "owner", "password": PASSWORD, "confirm_password": PASSWORD, **changes}
    if code is not None:
        body["setup_code"] = code
    return client.post("/api/setup", json=body, headers={"X-CSRF-Token": token}, environ_base=where)


def account_exists(client):
    return client.get("/api/setup/status").get_json()["setup_complete"]


class TestSetupNeedsTheCode:
    @pytest.mark.parametrize(
        "code", [None, "", "ABCD-EFGH-JKMP", "ABCD-EFGH", "\ud800", "é" * 100, "A" * 5000]
    )
    def test_without_the_right_code_nothing_happens(self, install, client, code):
        response = post_setup(client, code)
        assert response.status_code == 403
        assert "log" in response.get_json()["error"]
        assert not account_exists(client)
        assert not (install / "config.env").exists()

    def test_a_code_that_is_not_text_is_refused(self, install, client):
        assert post_setup(client, 5).status_code == 400
        assert not account_exists(client)

    @pytest.mark.parametrize("code", [CODE, "abcdefghjkmn", " abcd efgh jkmn "])
    def test_the_right_code_creates_the_account(self, install, client, code):
        assert post_setup(client, code).status_code == 200
        assert account_exists(client)

    def test_misread_characters_are_forgiven(self):
        assert setup_code.code_hash("O1l0-abcd-efgh") == setup_code.code_hash("0110-ABCD-EFGH")

    def test_the_code_is_checked_before_anything_else_is_revealed(self, install, client):
        response = post_setup(client, "wrong", username="x", confirm_password="other")
        assert response.status_code == 403

    def test_a_typing_mistake_in_the_password_does_not_use_up_the_code(self, install, client):
        assert post_setup(client, confirm_password="other").status_code == 400
        assert post_setup(client, password="short", confirm_password="short").status_code == 400
        assert post_setup(client).status_code == 200

    def test_the_code_is_worthless_once_an_account_exists(self, install, client):
        assert post_setup(client).status_code == 200
        response = post_setup(client, username="stranger")
        assert response.status_code == 400
        assert security.load_credentials()["username"] == "owner"

    @pytest.mark.parametrize("value", [None, ""])
    def test_a_server_without_a_code_refuses_setup(self, install, client, monkeypatch, value):
        """An empty hash must never match anything, an empty code included."""
        monkeypatch.delenv(setup_code.HASH_VARIABLE)
        if value is not None:
            monkeypatch.setenv(setup_code.HASH_VARIABLE, value)
        for code in ("", CODE, None):
            response = post_setup(client, code)
            assert response.status_code == 503
            assert "Restart BIND" in response.get_json()["error"]
        assert not account_exists(client)

    def test_sign_in_turned_off_does_not_open_setup(self, install, client, monkeypatch):
        monkeypatch.setitem(rss_server.live_config.env_snapshot, "BIND_AUTH_ENABLED", "false")
        assert post_setup(client, None).status_code == 403
        assert post_setup(client).status_code == 200


class TestGuessing:
    def test_wrong_codes_are_limited_but_never_lock_the_owner_out(self, install, client):
        answers = [post_setup(client, "wrong").status_code for _ in range(8)]
        assert answers == [403] * 5 + [429] * 3
        assert post_setup(client, "wrong", address="192.168.1.21").status_code == 403
        # The owner may share the guesser's address (a proxy, Docker's own
        # network, or a hostile page in the owner's browser).
        assert post_setup(client).status_code == 200

    def test_the_limit_ends(self):
        now = [0.0]
        wrong = setup_code.WrongCodes(clock=lambda: now[0])
        assert [wrong.too_many("a") for _ in range(6)] == [False] * 5 + [True]
        now[0] = setup_code.WRONG_WINDOW_SECONDS
        assert wrong.too_many("a") is False

    def test_the_count_cannot_grow_without_bound(self):
        wrong = setup_code.WrongCodes()
        for n in range(setup_code._ADDRESS_LIMIT + 50):
            wrong.too_many(str(n))
        assert len(wrong._seen) == setup_code._ADDRESS_LIMIT

    def test_codes_are_long_and_random(self):
        codes = {setup_code.new_code() for _ in range(200)}
        assert len(codes) == 200
        assert all(
            re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{4}(-[0-9A-HJKMNP-TV-Z]{4}){2}", c) for c in codes
        )

    def test_wrong_codes_are_in_the_security_log_without_the_code(self, install, client):
        post_setup(client, "guess-one-two")
        log = (install / "security.log").read_text()
        assert "SETUP_CODE_WRONG - 192.168.1.20" in log
        assert "guess" not in log


def test_the_code_and_its_hash_never_leave_through_the_web_server(install, client):
    secrets = (CODE, CODE.replace("-", ""), setup_code.code_hash(CODE))
    responses = [post_setup(client, "wrong"), post_setup(client, CODE, password="short")]
    responses += [client.get(p) for p in ("/setup", "/", "/health", "/feed.xml", "/api/me")]
    responses += [client.get(p) for p in ("/api/setup/status", "/api/settings", "/api/logs")]
    responses.append(post_setup(client))
    for response in responses:
        sent = response.get_data(as_text=True) + str(response.headers)
        assert not any(secret in sent for secret in secrets)
    files = [p.read_bytes().decode("utf-8", "replace") for p in install.iterdir() if p.is_file()]
    assert not any(secret in text for secret in secrets for text in files)


class TestSignInTurnedOff:
    """No account is needed, so the page opens and collection follows the settings."""

    def test_the_setup_page_is_only_forced_with_sign_in_on(self, install, client, monkeypatch):
        assert client.get("/").headers.get("Location") == "/setup"
        monkeypatch.setitem(rss_server.live_config.env_snapshot, "BIND_AUTH_ENABLED", "false")
        assert client.get("/").headers.get("Location") is None


class TestNothingIsCollectedBeforeAnAccountExists:
    @pytest.fixture
    def daemon(self, tmp_path, monkeypatch):
        import schedule

        monkeypatch.setattr(security, "CREDENTIALS_FILE", str(tmp_path / "credentials.json"))
        monkeypatch.setattr(bind, "is_setup_complete", security.is_setup_complete)
        schedule.clear()
        runs = []

        def make(env=None):
            config = LiveConfig(str(tmp_path / "config.env"), env=env or {})
            return DaemonContext(
                data_dir=str(tmp_path),
                interval=60,
                live_config=config,
                run_job=lambda: runs.append("run"),
                maybe_beat=lambda **kwargs: None,
            )

        yield tmp_path, make, runs
        schedule.clear()

    def test_the_account_starts_collection_at_once(self, daemon):
        folder, make, runs = daemon
        ctx = make({"SCRAPING_ENABLED": "true"})
        (folder / ".trigger").touch()
        loop_tick(ctx)
        loop_tick(ctx)
        assert runs == []
        (folder / "credentials.json").write_text("{}")
        loop_tick(ctx)
        assert runs == ["run"]

    def test_setup_leaves_collection_to_the_owner(self, daemon):
        """The setting is saved before the account, so no tick can see an
        account together with the old setting."""
        folder, make, runs = daemon
        ctx = make()
        loop_tick(ctx)
        ConfigManager(str(folder / "config.env")).write_config({"SCRAPING_ENABLED": "false"})
        (folder / "credentials.json").write_text("{}")
        loop_tick(ctx)
        assert runs == []

    def test_sign_in_turned_off_collects_without_an_account(self, daemon):
        _, make, runs = daemon
        loop_tick(make({"BIND_AUTH_ENABLED": "false"}))
        assert runs == ["run"]

    @pytest.mark.parametrize("content", ["{}", "", "damaged"])
    def test_an_install_with_an_account_collects_as_before(self, daemon, content):
        folder, make, runs = daemon
        (folder / "credentials.json").write_text(content)
        loop_tick(make())
        assert runs == ["run"]


@pytest.fixture
def copy(tmp_path):
    """A separate copy of BIND's code, so its processes use their own data folder."""
    shutil.copytree(ROOT / "src", tmp_path / "src", ignore=shutil.ignore_patterns("static"))
    (tmp_path / "data").mkdir()
    return tmp_path


def environment(copy, **extra):
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
    return {
        **keep,
        "PYTHONPATH": str(copy),
        "BIND_DB_PATH": str(copy / "data" / "bind.db"),
        "BIND_LOG_DIR": str(copy / "data" / "logs"),
        **extra,
    }


class TestWhatTheLogSays:
    def start(self, copy, **extra):
        result = subprocess.run(
            [sys.executable, "-m", "src.setup_code"],
            cwd=copy,
            env=environment(copy, **extra),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout.strip(), result.stderr

    def test_each_start_prints_a_new_code_and_returns_only_its_hash(self, copy):
        (hash_1, log_1), (hash_2, log_2) = self.start(copy), self.start(copy)
        code_1, code_2 = (CODE_LINE.search(log).group(1) for log in (log_1, log_2))
        assert code_1 != code_2
        assert (hash_1, hash_2) == (setup_code.code_hash(code_1), setup_code.code_hash(code_2))
        assert "collects nothing" in log_1
        assert "archive" not in log_1
        # Nothing about it is written to the data folder.
        written = [p for p in (copy / "data").rglob("*") if p.is_file()]
        assert not any(code_1 in p.read_text() or hash_1 in p.read_text() for p in written)

    def test_an_install_with_an_account_gets_no_code(self, copy):
        (copy / "data" / "credentials.json").write_text("{}")
        assert self.start(copy) == ("", "")

    def test_an_archive_without_an_account_is_kept_and_explained(self, copy):
        path = copy / "data" / "bind.db"
        store = MagnetStore(str(path))
        store.add_magnet("a" * 40, "Book", "2026-12-01")
        store.close()
        _, log = self.start(copy)
        assert "existing archive with 1 item." in log
        assert "It is kept" in log
        assert "MIGRATION.md" in log
        assert sqlite3.connect(path).execute("SELECT title FROM magnets").fetchall() == [("Book",)]

    def test_an_empty_or_unreadable_archive(self, copy):
        path = copy / "data" / "bind.db"
        MagnetStore(str(path)).close()
        assert "archive" not in self.start(copy)[1]
        path.write_bytes(b"not a database" * 100)
        assert "Found an existing archive." in self.start(copy)[1]

    def test_with_sign_in_off_it_says_that_no_account_is_needed(self, copy):
        _, log = self.start(copy, BIND_AUTH_ENABLED="false")
        assert "works without an" in log
        assert "collects nothing" not in log


def test_the_real_collector_contacts_nobody_before_an_account_exists(copy):
    """The daemon as the image runs it, pointed at a source site on this machine."""
    with source_site() as site:
        site.feed([1])
        site.books([1])
        process = subprocess.Popen(
            [sys.executable, "-m", "src.bind", "daemon"],
            cwd=copy,
            env=environment(copy, ABB_URL=site.url),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        output = []
        reader = threading.Thread(target=lambda: output.extend(process.stdout))
        reader.start()
        try:
            wait_until(lambda: any("Daemon running" in line for line in output))
            time.sleep(2.5)
            assert site.requests == []
            assert any("until an administrator account exists" in line for line in output)
            (copy / "data" / "credentials.json").write_text("{}")
            wait_until(lambda: "/book-1/" in site.requests)
        finally:
            process.terminate()
            process.wait(30)
            reader.join(10)
            process.stdout.close()


def wait_until(condition, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)
