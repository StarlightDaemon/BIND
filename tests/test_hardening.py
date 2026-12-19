"""Release-candidate hardening: logout, paging bounds, lockout expiry, feed text, proxy warning."""

import json
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from src import security
from src.core.storage import strip_xml_control_chars

HASH_A = "a" * 40
PASSWORD = "Secure1!Staple"


@pytest.fixture
def account(tmp_path, monkeypatch, set_live_flag):
    """A real account in a temp credentials file, with auth switched on."""
    path = tmp_path / "account.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
    monkeypatch.setattr(security, "log_security_event", lambda *args: None)
    # rss_server reads the same file through its own imported names.
    monkeypatch.setattr("src.rss_server.load_credentials", security.load_credentials)
    monkeypatch.setattr("src.rss_server.is_setup_complete", security.is_setup_complete)
    monkeypatch.setattr("src.rss_server.log_security_event", lambda *args: None)
    set_live_flag("BIND_AUTH_ENABLED", "true")
    assert security.save_credentials("admin", PASSWORD)[0]
    return path


def _post(browser, path, payload=None):
    csrf = browser.get("/api/csrf-token").get_json()["csrf_token"]
    return browser.post(path, json=payload or {}, headers={"X-CSRF-Token": csrf})


def _login(browser, password=PASSWORD):
    return _post(browser, "/api/login", {"username": "admin", "password": password})


def _browser_with_cookie(app, value):
    browser = app.test_client()
    browser.set_cookie("session", value)
    return browser


# --- 1. Logout ends the session on the server --------------------------------


class TestLogoutEndsSessions:
    def test_copied_cookie_refused_after_logout(self, client, account):
        assert _login(client).status_code == 200
        copied = client.get_cookie("session").value
        thief = _browser_with_cookie(client.application, copied)
        assert thief.get("/api/settings").status_code == 200

        assert _post(client, "/api/logout").status_code == 200

        assert thief.get("/api/settings").status_code == 401
        assert client.get("/api/settings").status_code == 401

    def test_login_works_after_logout(self, client, account):
        assert _login(client).status_code == 200
        _post(client, "/api/logout")
        assert _login(client).status_code == 200
        assert client.get("/api/settings").status_code == 200

    def test_logout_ends_only_this_session(self, client, account):
        other = client.application.test_client()
        assert _login(client).status_code == 200
        assert _login(other).status_code == 200
        assert other.get("/api/settings").status_code == 200

        _post(client, "/api/logout")

        assert client.get("/api/settings").status_code == 401
        assert other.get("/api/settings").status_code == 200

    def test_anonymous_logout_does_not_rotate_epoch(self, client, account):
        assert _login(client).status_code == 200
        before = json.loads(account.read_text()).get("session_epoch")
        stranger = client.application.test_client()
        assert _post(stranger, "/api/logout").status_code == 200
        assert json.loads(account.read_text()).get("session_epoch") == before
        assert client.get("/api/settings").status_code == 200

    def test_logout_deletes_record_keeps_epoch_and_file_private(self, client, account):
        assert _login(client).status_code == 200
        before = json.loads(account.read_text())
        assert len(before["sessions"]) == 1
        _post(client, "/api/logout")
        after = json.loads(account.read_text())
        assert after["session_epoch"] == before["session_epoch"]
        assert after["sessions"] == {}
        assert (account.stat().st_mode & 0o777) == 0o600

    def test_version_3_file_without_epoch_still_logs_in(self, client, account):
        record = json.loads(account.read_text())
        for key in ("session_epoch", "session_salt", "sessions", "totp"):
            record.pop(key, None)
        record["version"] = 3
        account.write_text(json.dumps(record))
        assert _login(client).status_code == 200
        assert client.get("/api/settings").status_code == 200
        upgraded = json.loads(account.read_text())
        assert upgraded["version"] == 4
        assert upgraded["session_epoch"] and upgraded["session_salt"]
        _post(client, "/api/logout")
        assert _login(client).status_code == 200

    def test_binding_is_salt_and_epoch_not_the_hash(self, account):
        import hashlib

        record = json.loads(account.read_text())
        material = f"{record['session_salt']}\n{record['session_epoch']}"
        assert security.session_version(record) == hashlib.sha256(material.encode()).hexdigest()
        assert security.session_version(dict(record, password_hash="other")) == (
            security.session_version(record)
        )
        assert security.session_version({"password_hash": "x"}) is None

    def test_password_change_still_ends_sessions(self, client, account):
        assert _login(client).status_code == 200
        before = security.session_version(security.load_credentials())
        assert security.change_password(PASSWORD, "FreshPass2!Staple")[0]
        assert security.session_version(security.load_credentials()) != before
        assert client.get("/api/settings").status_code == 401

    def test_non_string_epoch_is_rejected_as_malformed(self, account):
        record = json.loads(account.read_text())
        record["session_epoch"] = 5
        account.write_text(json.dumps(record))
        assert security.load_credentials() == {}


# --- 2. Page bounds ----------------------------------------------------------


class TestPageBounds:
    @pytest.mark.parametrize(
        "page",
        ["99999999999999999999999", "9" * 5000, "-5", "0", "abc", "", "1.5", "1000001"],
    )
    def test_odd_page_values_never_error(self, client, fresh_store, page):
        fresh_store.add_magnet(HASH_A, "Book", "2024-01-01")
        resp = client.get(f"/api/magnets?page={page}")
        assert resp.status_code == 200
        assert resp.get_json()["page"] >= 1

    def test_huge_page_is_clamped_and_empty(self, client, fresh_store):
        fresh_store.add_magnet(HASH_A, "Book", "2024-01-01")
        data = client.get("/api/magnets?page=99999999999999999999999").get_json()
        assert data["page"] == 1_000_000
        assert data["magnets"] == []

    def test_huge_page_with_search_term(self, client, fresh_store):
        fresh_store.add_magnet(HASH_A, "Book", "2024-01-01")
        resp = client.get("/api/magnets?q=Book&page=99999999999999999999999")
        assert resp.status_code == 200

    def test_logs_and_metrics_take_no_numeric_parameters(self, client):
        # Nothing to clamp: extra numeric parameters are ignored.
        assert client.get("/api/logs?limit=99999999999999999999999").status_code == 200
        assert client.get("/api/metrics?limit=99999999999999999999999&page=9e99").status_code == 200


# --- 3. Failed-login counts expire -------------------------------------------


def _iso(minutes_ago):
    stamp = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return stamp.isoformat(timespec="microseconds").replace("+00:00", "Z")


class TestFailureCountsExpire:
    @pytest.fixture
    def creds(self, tmp_path, monkeypatch):
        path = tmp_path / "creds.json"
        monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
        monkeypatch.setattr(security, "log_security_event", lambda *args: None)
        assert security.save_credentials("admin", PASSWORD)[0]
        return path

    def _seed(self, path, ip, count, last_failed_at):
        record = json.loads(path.read_text())
        entry = {"count": count, "locked_until": None}
        if last_failed_at is not None:
            entry["last_failed_at"] = last_failed_at
        record["failed_by_ip"][ip] = entry
        path.write_text(json.dumps(record))

    def test_failure_is_timestamped(self, creds):
        security.record_failed_login("1.1.1.1")
        entry = json.loads(creds.read_text())["failed_by_ip"]["1.1.1.1"]
        assert entry["count"] == 1
        assert entry["last_failed_at"]

    def test_old_typos_do_not_add_up(self, creds):
        limit = security.MAX_FAILED_ATTEMPTS
        self._seed(creds, "1.1.1.1", limit - 1, _iso(security.LOCKOUT_DURATION_MINUTES + 5))
        security.record_failed_login("1.1.1.1")
        entry = json.loads(creds.read_text())["failed_by_ip"]["1.1.1.1"]
        assert entry["count"] == 1
        assert security.is_account_locked(ip="1.1.1.1")[0] is False

    def test_recent_failures_still_count(self, creds):
        limit = security.MAX_FAILED_ATTEMPTS
        self._seed(creds, "1.1.1.1", limit - 1, _iso(1))
        security.record_failed_login("1.1.1.1")
        assert security.is_account_locked(ip="1.1.1.1")[0] is True

    def test_stale_entries_for_other_addresses_are_dropped(self, creds):
        self._seed(creds, "8.8.8.8", 3, _iso(security.LOCKOUT_DURATION_MINUTES + 5))
        self._seed(creds, "9.9.9.9", 2, _iso(1))
        security.record_failed_login("1.1.1.1")
        seen = json.loads(creds.read_text())["failed_by_ip"]
        assert "8.8.8.8" not in seen
        assert seen["9.9.9.9"]["count"] == 2

    def test_record_without_timestamp_loads_and_is_treated_as_old(self, creds):
        self._seed(creds, "1.1.1.1", 4, None)
        assert security.load_credentials()["failed_by_ip"]["1.1.1.1"]["count"] == 4
        assert security.is_account_locked(ip="1.1.1.1")[0] is False
        security.record_failed_login("1.1.1.1")
        entry = json.loads(creds.read_text())["failed_by_ip"]["1.1.1.1"]
        assert entry["count"] == 1

    def test_unreadable_timestamp_is_treated_as_old(self, creds):
        self._seed(creds, "1.1.1.1", 4, "not-a-time")
        security.record_failed_login("1.1.1.1")
        assert json.loads(creds.read_text())["failed_by_ip"]["1.1.1.1"]["count"] == 1


class TestGlobalFailureCountExpires:
    @pytest.fixture
    def creds(self, tmp_path, monkeypatch):
        path = tmp_path / "creds.json"
        monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
        monkeypatch.setattr(security, "log_security_event", lambda *args: None)
        assert security.save_credentials("admin", PASSWORD)[0]
        return path

    def _seed(self, path, count, last_failed_at):
        record = json.loads(path.read_text())
        record["failed_attempts"] = count
        if last_failed_at is not None:
            record["last_failed_at"] = last_failed_at
        path.write_text(json.dumps(record))

    def test_failure_stamps_the_account(self, creds):
        security.record_failed_login("1.1.1.1")
        record = json.loads(creds.read_text())
        assert record["failed_attempts"] == 1
        assert record["last_failed_at"]

    def test_old_trickle_does_not_lock_everyone_out(self, creds):
        ceiling = security.GLOBAL_MAX_FAILED_ATTEMPTS
        self._seed(creds, ceiling - 1, _iso(security.LOCKOUT_DURATION_MINUTES + 5))
        security.record_failed_login("2.2.2.2")
        record = json.loads(creds.read_text())
        assert record["failed_attempts"] == 1
        assert record["locked_until"] is None
        assert security.is_account_locked(ip="3.3.3.3")[0] is False

    def test_recent_failures_still_reach_the_ceiling(self, creds):
        ceiling = security.GLOBAL_MAX_FAILED_ATTEMPTS
        self._seed(creds, ceiling - 1, _iso(1))
        security.record_failed_login("2.2.2.2")
        assert security.is_account_locked(ip="3.3.3.3")[0] is True

    def test_record_without_timestamp_loads_and_restarts_the_count(self, creds):
        ceiling = security.GLOBAL_MAX_FAILED_ATTEMPTS
        self._seed(creds, ceiling - 1, None)
        assert security.load_credentials()["failed_attempts"] == ceiling - 1
        security.record_failed_login("2.2.2.2")
        assert json.loads(creds.read_text())["failed_attempts"] == 1
        assert security.is_account_locked()[0] is False

    def test_file_keeps_private_mode(self, creds):
        security.record_failed_login("1.1.1.1")
        assert creds.stat().st_mode & 0o777 == 0o600


# --- 4. Control characters in titles -----------------------------------------


class TestControlCharacters:
    def test_strip_keeps_tab_newline_and_text(self):
        assert strip_xml_control_chars("a\x01b\x0bc\td\ne\rf\x1fg") == "abc\td\ne\rfg"

    def test_title_is_cleaned_when_stored(self, fresh_store):
        fresh_store.add_magnet(HASH_A, "Bad\x01Title\x0b", "2024-01-01")
        assert fresh_store.recent()[0]["title"] == "BadTitle"

    def test_feed_parses_with_stored_control_characters(self, client, fresh_store):
        # Written straight to the table, as an older version would have stored it.
        fresh_store._conn.execute(
            "INSERT INTO magnets (info_hash, title, collected_date, collected_at)"
            " VALUES (?, ?, ?, ?)",
            (HASH_A, "Bad\x01Title\x0b\ufffe\uffff End", "2024-01-01", "2024-01-01T00:00:00.000Z"),
        )
        resp = client.get("/feed.xml")
        root = ET.fromstring(resp.data)
        titles = [t.text for t in root.iter("title")]
        assert "BadTitle End" in titles


# --- 5. Untrusted proxy warning and lockout message --------------------------


def _request(peer, forwarded=None):
    req = MagicMock()
    req.remote_addr = peer
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    req.headers.get = lambda key, default="": headers.get(key, default)
    return req


class TestUntrustedProxyWarning:
    @pytest.fixture(autouse=True)
    def reset(self, monkeypatch):
        monkeypatch.setattr(security, "_proxy_warning_logged", False)

    def _warnings(self, caplog):
        return [r for r in caplog.records if "BIND_TRUSTED_PROXIES" in r.getMessage()]

    def test_warns_once_naming_the_peer(self, caplog):
        caplog.set_level(logging.WARNING, logger="BIND.security")
        for _ in range(3):
            assert security.get_client_ip(_request("172.18.0.5", "203.0.113.9")) == "172.18.0.5"
        found = self._warnings(caplog)
        assert len(found) == 1
        assert found[0].levelno == logging.WARNING
        assert "172.18.0.5" in found[0].getMessage()

    def test_no_warning_without_forwarded_header(self, caplog):
        caplog.set_level(logging.WARNING, logger="BIND.security")
        security.get_client_ip(_request("172.18.0.5"))
        assert not self._warnings(caplog)

    def test_no_warning_for_public_peer(self, caplog):
        caplog.set_level(logging.WARNING, logger="BIND.security")
        security.get_client_ip(_request("203.0.113.5", "198.51.100.1"))
        assert not self._warnings(caplog)

    def test_no_warning_for_trusted_proxy(self, caplog):
        caplog.set_level(logging.WARNING, logger="BIND.security")
        security.get_client_ip(_request("127.0.0.1", "203.0.113.9"))
        assert not self._warnings(caplog)

    def test_trust_decision_is_unchanged(self):
        assert security.get_client_ip(_request("10.1.2.3", "203.0.113.9")) == "10.1.2.3"


class TestLockedLoginMessage:
    def test_locked_login_is_429_with_minutes(self, client, account):
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("127.0.0.1")
        resp = _login(client, PASSWORD)
        assert resp.status_code == 429
        assert "Too many failed sign-in attempts" in resp.get_json()["error"]
        assert "minutes" in resp.get_json()["error"]

    def test_wrong_password_below_limit_is_still_401(self, client, account):
        resp = _login(client, "WrongPass1!")
        assert resp.status_code == 401
        assert resp.get_json()["error"] == "Invalid credentials"


# --- 5. Content-Security-Policy ----------------------------------------------


class TestContentSecurityPolicy:
    POLICY = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    )

    @pytest.mark.parametrize("path", ["/", "/api/csrf-token", "/health"])
    def test_policy_is_sent(self, client, path):
        assert client.get(path).headers.get("Content-Security-Policy") == self.POLICY

    def test_scripts_stay_strict(self, client):
        policy = client.get("/").headers["Content-Security-Policy"]
        script_src = next(p for p in policy.split("; ") if p.startswith("script-src"))
        assert script_src == "script-src 'self'"


# --- Further response headers -------------------------------------------------


class TestMoreHeaders:
    @pytest.mark.parametrize("path", ["/", "/api/me", "/health", "/feed.xml"])
    def test_on_every_response(self, client, path):
        headers = client.get(path).headers
        assert headers["Permissions-Policy"] == (
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        )
        assert headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert headers["X-Permitted-Cross-Domain-Policies"] == "none"

    @pytest.mark.parametrize("path", ["/", "/api/me", "/health"])
    def test_resource_policy(self, client, path):
        assert client.get(path).headers["Cross-Origin-Resource-Policy"] == "same-origin"

    def test_feed_can_be_read_from_other_sites(self, client):
        assert "Cross-Origin-Resource-Policy" not in client.get("/feed.xml").headers

    def test_no_hsts_over_plain_http(self, client):
        assert "Strict-Transport-Security" not in client.get("/").headers

    def test_hsts_with_secure_cookies(self, client, monkeypatch):
        monkeypatch.setitem(client.application.config, "SESSION_COOKIE_SECURE", True)
        for path in ("/", "/feed.xml"):
            headers = client.get(path).headers
            assert headers["Strict-Transport-Security"] == "max-age=31536000"
