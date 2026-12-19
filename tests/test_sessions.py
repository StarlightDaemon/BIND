"""Server-side sessions: idle and absolute limits, sign-out, the devices list."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from src import security

PASSWORD = "Secure1!Staple"
START = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(security, "_now", c)
    return c


@pytest.fixture
def events(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr(security, "log_security_event", lambda *args: seen.append(args))
    monkeypatch.setattr("src.rss_server.log_security_event", lambda *args: seen.append(args))
    return seen


@pytest.fixture
def account(tmp_path, monkeypatch, set_live_flag, events, clock):
    path = tmp_path / "credentials.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
    monkeypatch.setattr("src.rss_server.is_setup_complete", security.is_setup_complete)
    set_live_flag("BIND_AUTH_ENABLED", "true")
    assert security.save_credentials("admin", PASSWORD)[0]
    events.clear()
    return path


def _record(path):
    return json.loads(path.read_text())


def _post(browser, path, payload=None, headers=None):
    csrf = browser.get("/api/csrf-token").get_json()["csrf_token"]
    return browser.post(path, json=payload or {}, headers={"X-CSRF-Token": csrf, **(headers or {})})


def _login(browser, user_agent="TestBrowser/1.0"):
    return _post(
        browser,
        "/api/login",
        {"username": "admin", "password": PASSWORD},
        headers={"User-Agent": user_agent},
    )


def _browser_with_cookie(app, value):
    browser = app.test_client()
    browser.set_cookie("session", value)
    return browser


BACKGROUND = {"X-BIND-Background": "1"}


class TestSignIn:
    def test_login_creates_a_record(self, client, account):
        assert _login(client).status_code == 200
        sessions = _record(account)["sessions"]
        assert len(sessions) == 1
        entry = next(iter(sessions.values()))
        assert entry["ip"] == entry["last_ip"] == "127.0.0.1"
        assert entry["user_agent"] == "TestBrowser/1.0"
        assert entry["device"] in _record(account)["trusted_devices"]
        assert entry["created_at"] == entry["last_seen_at"]
        with client.session_transaction() as sess:
            assert next(iter(sessions)) == sess["sid"]
            assert "authenticated" not in sess

    def test_user_agent_is_trimmed_and_printable(self, client, account):
        assert _login(client, "A\x01B" + "x" * 500).status_code == 200
        entry = next(iter(_record(account)["sessions"].values()))
        assert entry["user_agent"].startswith("AB")
        assert len(entry["user_agent"]) == 200

    def test_each_sign_in_is_its_own_session(self, client, account):
        other = client.application.test_client()
        assert _login(client).status_code == 200
        assert _login(other).status_code == 200
        assert len(_record(account)["sessions"]) == 2

    def test_changed_binding_voids_the_sign_in(self, client, account, monkeypatch):
        original = security.check_password

        def check_then_change(*args, **kwargs):
            result = original(*args, **kwargs)
            security.rotate_session_epoch()  # e.g. a password change meanwhile
            return result

        monkeypatch.setattr("src.rss_server.check_password", check_then_change)
        resp = _login(client)
        assert resp.status_code == 409
        assert _record(account)["sessions"] == {}
        assert client.get("/api/settings").status_code == 401

    def test_unknown_sid_in_a_signed_cookie_is_refused(self, client, account):
        assert _login(client).status_code == 200
        with client.session_transaction() as sess:
            sess["sid"] = "made-up"
        assert client.get("/api/settings").status_code == 401

    def test_old_style_cookie_is_refused(self, client, account):
        record = _record(account)
        with client.session_transaction() as sess:
            sess["authenticated"] = True
            sess["credential_version"] = security.session_version(record)
        assert client.get("/api/settings").status_code == 401


class TestSignOut:
    def test_failed_sign_out_can_be_retried(self, client, account, events, monkeypatch):
        assert _login(client).status_code == 200
        with monkeypatch.context() as patch:
            patch.setattr(security, "_save_credentials_raw", lambda creds: False)
            response = _post(client, "/api/logout")
        assert response.status_code == 503
        assert response.get_json()["ok"] is False
        assert not any(event[0] == "LOGOUT" for event in events)
        assert client.get("/api/me").get_json()["authenticated"]
        assert _post(client, "/api/logout").status_code == 200
        assert not client.get("/api/me").get_json()["authenticated"]

    def test_repeated_revocation_is_idempotent(self, client, account):
        assert _login(client).status_code == 200
        with client.session_transaction() as sess:
            sid = sess["sid"]
        assert security.end_session(sid)
        assert security.end_session(sid)

    def test_copied_cookie_refused_after_sign_out(self, client, account):
        assert _login(client).status_code == 200
        copied = client.get_cookie("session").value
        thief = _browser_with_cookie(client.application, copied)
        assert thief.get("/api/settings").status_code == 200
        assert _post(client, "/api/logout").status_code == 200
        assert thief.get("/api/settings").status_code == 401
        assert thief.get("/api/me").get_json()["authenticated"] is False

    def test_sign_out_logs_the_account_name(self, client, account, events):
        assert _login(client).status_code == 200
        _post(client, "/api/logout")
        assert ("LOGOUT", "admin", "127.0.0.1") in events

    def test_anonymous_sign_out_changes_nothing(self, client, account, events):
        assert _login(client).status_code == 200
        before = account.read_text()
        stranger = client.application.test_client()
        assert _post(stranger, "/api/logout").status_code == 200
        assert account.read_text() == before
        assert not any(e[0] == "LOGOUT" for e in events)

    def test_sign_out_of_an_idle_session_removes_its_record(self, client, account, clock):
        assert _login(client).status_code == 200
        clock.advance(minutes=45)
        _post(client, "/api/logout")
        clock.advance(minutes=-45)  # even with the clock turned back it stays gone
        assert _record(account)["sessions"] == {}
        assert client.get("/api/settings").status_code == 401


class TestLimits:
    def test_idle_session_is_refused_with_reason(self, client, account, clock):
        assert _login(client).status_code == 200
        clock.advance(minutes=security.SESSION_IDLE_MINUTES - 1)
        assert client.get("/api/settings").status_code == 200
        clock.advance(minutes=security.SESSION_IDLE_MINUTES)
        resp = client.get("/api/settings")
        assert resp.status_code == 401
        assert resp.get_json()["reason"] == "idle"
        me = client.get("/api/me").get_json()
        assert me["authenticated"] is False
        assert me["reason"] == "idle"

    def test_activity_keeps_a_session_alive(self, client, account, clock):
        assert _login(client).status_code == 200
        for _ in range(10):
            clock.advance(minutes=20)
            assert client.get("/api/settings").status_code == 200

    def test_absolute_limit(self, client, account, clock):
        assert _login(client).status_code == 200
        for _ in range(3):
            clock.advance(minutes=25)
            assert client.get("/api/settings").status_code == 200
        # Jump to just before the limit, as if the page had been used all week.
        record = _record(account)
        entry = next(iter(record["sessions"].values()))
        clock.now = START + timedelta(days=security.SESSION_ABSOLUTE_DAYS, minutes=-1)
        entry["last_seen_at"] = clock.now.isoformat().replace("+00:00", "Z")
        account.write_text(json.dumps(record))
        assert client.get("/api/settings").status_code == 200
        clock.advance(minutes=1)
        resp = client.get("/api/settings")
        assert resp.status_code == 401
        assert resp.get_json()["reason"] == "expired"
        assert client.get("/api/me").get_json()["reason"] == "expired"

    def test_background_requests_do_not_extend(self, client, account, clock):
        assert _login(client).status_code == 200
        for _ in range(5):
            clock.advance(minutes=5)
            assert client.get("/api/magnets", headers=BACKGROUND).status_code == 200
        clock.advance(minutes=6)  # 31 minutes after the last request the user caused
        resp = client.get("/api/magnets", headers=BACKGROUND)
        assert resp.status_code == 401
        assert resp.get_json()["reason"] == "idle"
        # A click does not bring it back either.
        assert client.get("/api/settings").status_code == 401

    def test_background_request_writes_nothing(self, client, account, clock):
        assert _login(client).status_code == 200
        before = account.read_text()
        clock.advance(minutes=10)
        assert client.get("/api/magnets", headers=BACKGROUND).status_code == 200
        assert account.read_text() == before

    def test_last_seen_is_written_at_most_once_a_minute(self, client, account, clock, monkeypatch):
        assert _login(client).status_code == 200
        writes = []
        original = security._save_credentials_raw
        monkeypatch.setattr(
            security,
            "_save_credentials_raw",
            lambda creds, **kw: writes.append(1) or original(creds, **kw),
        )
        for _ in range(5):
            clock.advance(seconds=10)
            assert client.get("/api/settings").status_code == 200
        assert writes == []
        clock.advance(seconds=15)  # 65 s since sign-in
        assert client.get("/api/settings").status_code == 200
        assert client.get("/api/settings").status_code == 200
        assert writes == [1]
        entry = next(iter(_record(account)["sessions"].values()))
        assert security._parse_time(entry["last_seen_at"]) == clock.now

    def test_touch_does_not_revive_an_ended_session(self, account, clock):
        sid = security.start_session(
            "10.0.0.1", "ua", security.session_version(_record(account))
        ).sid
        clock.advance(minutes=31)
        before = account.read_text()
        security._touch_session(sid, "10.0.0.1")
        assert account.read_text() == before
        entry = _record(account)["sessions"][sid]
        assert security._session_end_reason(entry, clock.now) == "idle"

    @pytest.mark.parametrize(
        "entry",
        [
            {},
            {"created_at": "garbage", "last_seen_at": "2026-12-01T12:00:00Z"},
            {"created_at": "2026-12-01T12:00:00Z"},
            "not a dict",
        ],
    )
    def test_unreadable_record_is_not_signed_in(self, entry, clock):
        assert security._session_end_reason(entry, clock.now) is not None


class TestPruning:
    def test_ended_sessions_are_dropped_on_write(self, account, clock):
        binding = security.session_version(_record(account))
        old = security.start_session("10.0.0.1", "ua", binding).sid
        clock.advance(minutes=31)
        new = security.start_session("10.0.0.2", "ua", binding).sid
        sessions = _record(account)["sessions"]
        assert old not in sessions and new in sessions

    def test_at_most_fifty_sessions_least_recent_dropped(self, account, clock):
        binding = security.session_version(_record(account))
        sids = []
        for _ in range(security.MAX_SESSIONS + 3):
            clock.advance(seconds=1)
            sids.append(security.start_session("10.0.0.1", "ua", binding).sid)
        sessions = _record(account)["sessions"]
        assert len(sessions) == security.MAX_SESSIONS
        assert set(sids[3:]) == set(sessions)


class TestDevicesList:
    def test_lists_sessions_without_secrets(self, client, account, events):
        other = client.application.test_client()
        assert _login(other, "OtherBrowser").status_code == 200
        assert _login(client).status_code == 200
        resp = client.get("/api/sessions")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["remembered"] == []
        assert len(body["sessions"]) == 2
        current = [s for s in body["sessions"] if s["current"]]
        assert len(current) == 1 and current[0]["user_agent"] == "TestBrowser/1.0"
        assert set(current[0]) == {
            "id",
            "current",
            "created_at",
            "last_seen_at",
            "ip",
            "user_agent",
        }
        text = resp.get_data(as_text=True)
        for sid in _record(account)["sessions"]:
            assert sid not in text
            assert security.session_public_id(sid) in text
            assert not any(sid in repr(e) for e in events)

    def test_revoking_another_session_keeps_the_caller(self, client, account, events):
        other = client.application.test_client()
        assert _login(other).status_code == 200
        assert _login(client).status_code == 200
        target = next(
            s for s in client.get("/api/sessions").get_json()["sessions"] if not s["current"]
        )
        resp = _post(client, f"/api/sessions/{target['id']}/revoke")
        assert resp.status_code == 200
        assert resp.get_json()["current"] is False
        assert other.get("/api/settings").status_code == 401
        assert client.get("/api/settings").status_code == 200
        assert ("SESSION_REVOKED", "admin", "127.0.0.1", f"session={target['id']}") in events

    def test_revoking_the_current_session_signs_out(self, client, account):
        assert _login(client).status_code == 200
        own = client.get("/api/sessions").get_json()["sessions"][0]
        resp = _post(client, f"/api/sessions/{own['id']}/revoke")
        assert resp.status_code == 200 and resp.get_json()["current"] is True
        assert client.get("/api/settings").status_code == 401

    @pytest.mark.parametrize("bad", ["0123456789abcdef", "short", "x" * 40])
    def test_unknown_session_is_404(self, client, account, bad):
        assert _login(client).status_code == 200
        assert _post(client, f"/api/sessions/{bad}/revoke").status_code == 404

    def test_revoke_all_signs_out_everyone(self, client, account, events):
        other = client.application.test_client()
        assert _login(other).status_code == 200
        assert _login(client).status_code == 200
        before = _record(account)
        resp = _post(client, "/api/sessions/revoke-all")
        assert resp.status_code == 200
        after = _record(account)
        assert after["sessions"] == {} and after["trusted_devices"] == {}
        assert after["session_epoch"] != before["session_epoch"]
        assert after["session_salt"] == before["session_salt"]
        assert client.get("/api/settings").status_code == 401
        assert other.get("/api/settings").status_code == 401
        assert ("SESSIONS_REVOKED_ALL", "admin", "127.0.0.1") in events
        assert _login(client).status_code == 200

    def test_revoke_all_save_failure_is_500(self, client, account, monkeypatch):
        assert _login(client).status_code == 200
        monkeypatch.setattr("src.rss_server.revoke_all_sessions", lambda: False)
        assert _post(client, "/api/sessions/revoke-all").status_code == 500

    def test_password_change_ends_every_session(self, client, account):
        other = client.application.test_client()
        assert _login(other).status_code == 200
        assert _login(client).status_code == 200
        resp = _post(
            client,
            "/api/settings/password",
            {
                "current_password": PASSWORD,
                "new_password": "NewSecure2@Staple",
                "confirm_new_password": "NewSecure2@Staple",
            },
        )
        assert resp.status_code == 200
        assert _record(account)["sessions"] == {}
        assert other.get("/api/settings").status_code == 401
        assert client.get("/api/settings").status_code == 401

    def test_routes_need_a_session(self, client, account):
        assert client.get("/api/sessions").status_code == 401
        assert _post(client, "/api/sessions/revoke-all").status_code == 401
        assert account.read_text()  # nothing happened
        assert _post(client, "/api/sessions/0123456789abcdef/revoke").status_code == 401


class TestSignInOff:
    def test_sessions_list_is_empty_and_changes_are_400(self, client, account, set_live_flag):
        set_live_flag("BIND_AUTH_ENABLED", "false")
        assert client.get("/api/sessions").get_json() == {"sessions": [], "remembered": []}
        assert _post(client, "/api/sessions/revoke-all").status_code == 400
        assert _post(client, "/api/sessions/0123456789abcdef/revoke").status_code == 400

    def test_me_without_sign_in(self, client, account, set_live_flag):
        set_live_flag("BIND_AUTH_ENABLED", "false")
        me = client.get("/api/me").get_json()
        assert me["authenticated"] is True and me["username"] is None
        assert "reason" not in me


def test_cookie_lifetime_matches_absolute_limit(flask_app):
    assert flask_app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(
        days=security.SESSION_ABSOLUTE_DAYS
    )


class TestClockWasWrong:
    """Times written while the clock was ahead do not outlive their limits."""

    @pytest.fixture
    def year_ahead(self, monkeypatch):

        state = {"now": datetime(2027, 12, 1, 12, 0, tzinfo=timezone.utc)}
        monkeypatch.setattr(security, "_now", lambda: state["now"])

        def correct_the_clock():
            state["now"] -= timedelta(days=365)

        return correct_the_clock

    @pytest.fixture
    def creds_file(self, tmp_path, monkeypatch):
        path = tmp_path / "credentials.json"
        monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
        assert security.save_credentials("admin", "Secure1!Staple")[0]
        return path

    def test_lockout_set_a_year_ahead_ends(self, creds_file, year_ahead):
        for _ in range(security.GLOBAL_MAX_FAILED_ATTEMPTS):
            security.record_failed_login("192.168.1.5")
        assert security.is_account_locked("192.168.1.5")[0]
        year_ahead()
        assert security.is_account_locked("192.168.1.5") == (False, None)
        # The counters from then are stale: one more failure does not lock.
        security.record_failed_login("192.168.1.5")
        assert not security.is_account_locked("192.168.1.5")[0]

    def test_device_lockout_set_a_year_ahead_ends(self, creds_file, year_ahead):
        creds = security.load_credentials()
        binding = security.session_version(creds)
        device = security.start_session("10.0.0.1", "ua", binding).device_id
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("10.0.0.1", device_id=device)
        assert security.is_account_locked("10.0.0.1", device_id=device)[0]
        year_ahead()
        assert not security._lock_state(security.load_credentials(), "10.0.0.1", device)

    def test_session_and_device_from_a_year_ahead_end(self, creds_file, year_ahead):
        binding = security.session_version(security.load_credentials())
        started = security.start_session("10.0.0.1", "ua", binding)
        year_ahead()
        creds = security.load_credentials()
        status = security.check_session(creds, started.sid, binding, ip="10.0.0.1", touch=False)
        assert status == (False, "expired")
        assert not security._is_trusted_device(creds, started.device_id)
        assert security.list_sessions(creds, started.sid) == []

    def test_small_clock_differences_are_tolerated(self, creds_file):

        now = security._now()
        ahead = (now + timedelta(minutes=1)).isoformat()
        entry = {"created_at": ahead, "last_seen_at": ahead}
        assert security._session_end_reason(entry, now) is None
        assert not security._device_is_stale({"last_used_at": ahead}, now)
