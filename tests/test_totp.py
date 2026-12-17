"""Two-step sign-in: TOTP codes, backup codes, the pending sign-in and re-checks."""

import hashlib
import json
import re
import threading
from datetime import datetime, timedelta, timezone

import pytest
from pyotp import TOTP
from src import security
from src.config_manager import ConfigManager, LiveConfig

PASSWORD = "Secure1!Staple"
WRONG = "WrongPass1!xx"
START = datetime(2026, 12, 1, 12, 0, 5, tzinfo=timezone.utc)
BACKUP_RE = re.compile(r"[0-9a-hjkmnp-tv-z]{5}-[0-9a-hjkmnp-tv-z]{5}")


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


def _post(browser, path, payload=None):
    csrf = browser.get("/api/csrf-token").get_json()["csrf_token"]
    return browser.post(path, json=payload or {}, headers={"X-CSRF-Token": csrf})


def _login(browser, password=PASSWORD):
    return _post(browser, "/api/login", {"username": "admin", "password": password})


def _code(secret, clock, steps=0):
    return TOTP(secret).at(clock.now + timedelta(seconds=30 * steps))


@pytest.fixture
def signed_in(client, account):
    assert _login(client).status_code == 200
    return client


@pytest.fixture
def two_step(signed_in, account, clock, events):
    """Two-step sign-in switched on through the API; returns secret and backup codes."""
    resp = _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD})
    assert resp.status_code == 200
    secret = resp.get_json()["secret"]
    resp = _post(signed_in, "/api/2fa/enable", {"code": _code(secret, clock)})
    assert resp.status_code == 200
    clock.advance(seconds=30)  # the next code is a fresh one
    return {"secret": secret, "backup": resp.get_json()["backup_codes"]}


def _fresh_browser(client):
    return client.application.test_client()


def _start_sign_in(browser):
    resp = _login(browser)
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True, "two_factor_required": True}
    return resp


# ---------------------------------------------------------------------------
# Setting it up
# ---------------------------------------------------------------------------


class TestSetup:
    def test_setup_needs_the_password(self, signed_in, account):
        resp = _post(signed_in, "/api/2fa/setup", {})
        assert resp.status_code == 403
        body = resp.get_json()
        assert body["reauth_required"] is True and body["totp_required"] is False
        assert _record(account)["failed_attempts"] == 0
        resp = _post(signed_in, "/api/2fa/setup", {"current_password": WRONG})
        assert resp.status_code == 403
        record = _record(account)
        assert "pending_secret" not in record["totp"]
        assert sum(e["count"] for e in record["failed_by_device"].values()) == 1

    def test_setup_returns_secret_and_uri(self, signed_in, account, events):
        resp = _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD})
        assert resp.status_code == 200
        body = resp.get_json()
        assert re.fullmatch(r"[A-Z2-7]{32}", body["secret"])
        assert body["otpauth_uri"].startswith("otpauth://totp/BIND:admin?")
        assert f"secret={body['secret']}" in body["otpauth_uri"]
        assert "issuer=BIND" in body["otpauth_uri"]
        totp = _record(account)["totp"]
        assert totp["enabled"] is False and totp["pending_secret"] == body["secret"]
        assert body["secret"] not in repr(events)

    def test_enable_with_the_right_code(self, signed_in, account, clock, events):
        secret = _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD}).get_json()[
            "secret"
        ]
        resp = _post(signed_in, "/api/2fa/enable", {"code": _code(secret, clock)})
        assert resp.status_code == 200
        codes = resp.get_json()["backup_codes"]
        assert len(codes) == 10 and len(set(codes)) == 10
        assert all(BACKUP_RE.fullmatch(c) for c in codes)
        totp = _record(account)["totp"]
        assert totp["enabled"] is True and totp["secret"] == secret
        assert "pending_secret" not in totp
        assert totp["backup_codes"] == [
            hashlib.sha256(c.replace("-", "").encode()).hexdigest() for c in codes
        ]
        text = account.read_text()
        assert not any(c in text or c.replace("-", "") in text for c in codes)
        assert (
            "TOTP_ENABLED",
            "admin",
            "127.0.0.1",
            "other_sessions_ended=0 devices_forgotten=0",
        ) in events
        assert not any(c in repr(events) for c in codes)
        status = signed_in.get("/api/2fa/status").get_json()
        assert status == {"enabled": True, "backup_codes_left": 10}
        assert signed_in.get("/api/me").get_json()["totp_enabled"] is True

    def test_enable_signs_out_every_other_device(self, signed_in, client, account, clock, events):
        other = _fresh_browser(client)
        assert _login(other).status_code == 200
        third = _fresh_browser(client)
        assert _login(third).status_code == 200
        assert _post(third, "/api/logout").status_code == 200  # remembered, no session
        before = _record(account)
        assert len(before["sessions"]) == 2 and len(before["trusted_devices"]) == 3
        own_device = signed_in.get_cookie(security.DEVICE_COOKIE).value.split(".")[0]
        own_sid = next(sid for sid, e in before["sessions"].items() if e["device"] == own_device)
        secret = _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD}).get_json()[
            "secret"
        ]
        resp = _post(signed_in, "/api/2fa/enable", {"code": _code(secret, clock)})
        assert resp.status_code == 200
        record = _record(account)
        assert list(record["sessions"]) == [own_sid]
        assert list(record["trusted_devices"]) == [own_device]
        assert record["session_epoch"] != before["session_epoch"]
        # The caller stays signed in; the other browser is signed out, and the
        # remembered one no longer counts as trusted.
        assert signed_in.get("/api/2fa/status").status_code == 200
        assert signed_in.get("/api/me").get_json()["authenticated"] is True
        assert other.get("/api/2fa/status").status_code == 401
        third_cookie = third.get_cookie(security.DEVICE_COOKIE).value
        assert security.trusted_device_id(record, third_cookie) is None
        assert (
            "TOTP_ENABLED",
            "admin",
            "127.0.0.1",
            "other_sessions_ended=1 devices_forgotten=2",
        ) in events

    def test_enable_with_a_wrong_code_does_not_sign_anyone_out(self, signed_in, client, account):
        other = _fresh_browser(client)
        assert _login(other).status_code == 200
        _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD})
        assert _post(signed_in, "/api/2fa/enable", {"code": "000000"}).status_code == 400
        assert len(_record(account)["sessions"]) == 2
        assert other.get("/api/2fa/status").status_code == 200

    def test_enable_with_sign_in_off_ends_every_session(
        self, signed_in, client, account, clock, set_live_flag
    ):
        secret = _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD}).get_json()[
            "secret"
        ]
        set_live_flag("BIND_AUTH_ENABLED", "false")
        anonymous = _fresh_browser(client)
        assert (
            _post(anonymous, "/api/2fa/enable", {"code": _code(secret, clock)}).status_code == 200
        )
        record = _record(account)
        assert record["sessions"] == {} and record["trusted_devices"] == {}

    def test_enable_with_a_wrong_code_counts(self, signed_in, account, clock, events):
        _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD})
        resp = _post(signed_in, "/api/2fa/enable", {"code": "000000"})
        assert resp.status_code == 400
        assert _record(account)["totp"]["enabled"] is False
        assert events[-1][0] == "TOTP_FAILED" and "purpose=2fa_enable" in events[-1][3]

    def test_setup_expires_after_15_minutes(self, signed_in, account, clock):
        secret = _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD}).get_json()[
            "secret"
        ]
        clock.advance(minutes=security.TOTP_SETUP_MINUTES)
        resp = _post(signed_in, "/api/2fa/enable", {"code": _code(secret, clock)})
        assert resp.status_code == 400
        assert "Start again" in resp.get_json()["message"]
        assert _record(account)["totp"]["enabled"] is False

    def test_enable_without_setup(self, signed_in):
        resp = _post(signed_in, "/api/2fa/enable", {"code": "123456"})
        assert resp.status_code == 400
        assert _post(signed_in, "/api/2fa/enable", {}).status_code == 400

    def test_already_on(self, two_step, signed_in):
        assert _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD}).status_code == 409
        assert _post(signed_in, "/api/2fa/enable", {"code": "123456"}).status_code == 409

    def test_off_answers(self, signed_in):
        assert signed_in.get("/api/2fa/status").get_json() == {
            "enabled": False,
            "backup_codes_left": 0,
        }
        payload = {"current_password": PASSWORD, "code": "123456"}
        assert _post(signed_in, "/api/2fa/disable", payload).status_code == 409
        assert _post(signed_in, "/api/2fa/backup-codes", payload).status_code == 409

    def test_routes_need_a_session(self, client, account):
        assert client.get("/api/2fa/status").status_code == 401
        assert _post(client, "/api/2fa/setup", {"current_password": PASSWORD}).status_code == 401


# ---------------------------------------------------------------------------
# Two-step sign-in
# ---------------------------------------------------------------------------


class TestTwoStepSignIn:
    def test_password_alone_does_not_sign_in(self, two_step, client, account, events):
        browser = _fresh_browser(client)
        security.record_failed_login("127.0.0.1")
        events.clear()
        _start_sign_in(browser)
        assert browser.get("/api/settings").status_code == 401
        assert browser.get("/api/me").get_json()["authenticated"] is False
        record = _record(account)
        assert len(record["sessions"]) == 1  # only the fixture's own browser
        assert record["failed_by_ip"]["127.0.0.1"]["count"] == 1  # not cleared yet
        assert not any(e[0] == "LOGIN_SUCCESS" for e in events)
        with browser.session_transaction() as sess:
            assert set(sess) == {"pending_2fa", "csrf_token"}

    def test_right_code_completes_it(self, two_step, client, account, clock, events):
        browser = _fresh_browser(client)
        security.record_failed_login("127.0.0.1")
        _start_sign_in(browser)
        resp = _post(browser, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert resp.status_code == 200 and resp.get_json() == {"ok": True}
        assert browser.get("/api/settings").status_code == 200
        assert browser.get_cookie(security.DEVICE_COOKIE) is not None
        assert ("LOGIN_SUCCESS", "admin", "127.0.0.1") in events
        assert _record(account)["failed_by_ip"] == {}
        with browser.session_transaction() as sess:
            assert "pending_2fa" not in sess

    def test_pending_cookie_alone_never_passes(self, two_step, client, account):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        copied = _fresh_browser(client)
        copied.set_cookie("session", browser.get_cookie("session").value)
        for path in ("/api/settings", "/api/magnets", "/api/metrics", "/api/sessions", "/api/logs"):
            assert browser.get(path).status_code == 401
            assert copied.get(path).status_code == 401
        assert _post(browser, "/api/sessions/revoke-all").status_code == 401

    def test_pending_expires_after_5_minutes(self, two_step, client, clock):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        clock.advance(minutes=security.PENDING_2FA_MINUTES)
        resp = _post(browser, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert resp.status_code == 401
        assert resp.get_json()["reason"] == "pending_expired"
        with browser.session_transaction() as sess:
            assert "pending_2fa" not in sess

    def test_pending_void_after_epoch_rotation(self, two_step, client, clock):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        assert security.rotate_session_epoch()
        resp = _post(browser, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert resp.status_code == 401
        assert browser.get("/api/settings").status_code == 401

    def test_pending_void_after_two_step_turned_off(self, two_step, client, clock, signed_in):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        assert security.disable_totp()
        resp = _post(browser, "/api/login/2fa", {"code": "123456"})
        assert resp.status_code == 401

    @pytest.mark.parametrize(
        "pending",
        [None, "x", {"binding": "x", "at": 0}, {"binding": None, "at": 0}, {"at": True}],
    )
    def test_forged_or_missing_pending(self, two_step, client, clock, pending):
        browser = _fresh_browser(client)
        if pending is not None:
            with browser.session_transaction() as sess:
                sess["pending_2fa"] = pending
        resp = _post(browser, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert resp.status_code == 401

    def test_pending_from_the_future_is_refused(self, two_step, client, clock, account):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        clock.advance(minutes=-1)
        resp = _post(browser, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert resp.status_code == 401

    def test_missing_code_is_400(self, two_step, client):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        assert _post(browser, "/api/login/2fa", {}).status_code == 400
        assert _post(browser, "/api/login/2fa", {"code": ["1"]}).status_code == 400

    def test_wrong_codes_lock_out_like_wrong_passwords(
        self, two_step, client, account, clock, events
    ):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        events.clear()
        codes = [
            _post(browser, "/api/login/2fa", {"code": "000000"}).status_code
            for _ in range(security.MAX_FAILED_ATTEMPTS)
        ]
        assert codes == [401] * (security.MAX_FAILED_ATTEMPTS - 1) + [429]
        resp = _post(browser, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert resp.status_code == 429
        assert resp.get_json()["error"].startswith("Too many failed sign-in attempts.")
        assert _record(account)["failed_by_ip"]["127.0.0.1"]["count"] == 5
        assert events[0][0] == "TOTP_FAILED" and "purpose=login" in events[0][3]
        # The password step is locked too.
        assert _login(_fresh_browser(client)).status_code == 429

    def test_wrong_code_from_trusted_device_counts_on_the_device(
        self, two_step, signed_in, account, clock
    ):
        device_id = signed_in.get_cookie(security.DEVICE_COOKIE).value.split(".")[0]
        _post(signed_in, "/api/logout")
        _start_sign_in(signed_in)
        assert _post(signed_in, "/api/login/2fa", {"code": "000000"}).status_code == 401
        record = _record(account)
        assert record["failed_by_device"][device_id]["count"] == 1
        assert record["failed_by_ip"] == {} and record["failed_attempts"] == 0
        resp = _post(signed_in, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert resp.status_code == 200
        assert _record(account)["failed_by_device"] == {}

    def test_a_code_works_only_once(self, two_step, client, account, clock):
        first, second = _fresh_browser(client), _fresh_browser(client)
        code = _code(two_step["secret"], clock)
        _start_sign_in(first)
        _start_sign_in(second)
        assert _post(first, "/api/login/2fa", {"code": code}).status_code == 200
        assert _post(second, "/api/login/2fa", {"code": code}).status_code == 401
        # Nor the code before it, still inside the accepted window.
        clock.advance(seconds=10)
        older = _code(two_step["secret"], clock, steps=-1)
        assert _post(second, "/api/login/2fa", {"code": older}).status_code == 401
        clock.advance(seconds=30)
        assert (
            _post(second, "/api/login/2fa", {"code": _code(two_step["secret"], clock)}).status_code
            == 200
        )

    def test_a_code_works_once_in_parallel(self, two_step, account, clock):
        code = _code(two_step["secret"], clock)
        results = []
        barrier = threading.Barrier(4)

        def attempt():
            barrier.wait()
            results.append(security.verify_second_factor(code, "10.0.0.1").ok)

        threads = [threading.Thread(target=attempt) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(results) == [False, False, False, True]

    def test_neighbouring_steps_only(self, two_step, account, clock):
        secret = two_step["secret"]
        clock.advance(seconds=60)  # well past the step used to switch it on
        assert not security.verify_second_factor(_code(secret, clock, -2), "10.0.0.1").ok
        assert not security.verify_second_factor(_code(secret, clock, 2), "10.0.0.1").ok
        assert security.verify_second_factor(_code(secret, clock, -1), "10.0.0.1").ok
        assert security.verify_second_factor(_code(secret, clock, 1), "10.0.0.1").ok

    @pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef", "x" * 100, "12 34 5"])
    def test_malformed_codes_are_wrong(self, two_step, account, bad):
        result = security.verify_second_factor(bad, "10.0.0.1")
        assert not result.ok and result.code_wrong
        assert _record(account)["failed_by_ip"]["10.0.0.1"]["count"] == 1

    def test_code_with_spaces_is_accepted(self, two_step, account, clock):
        code = _code(two_step["secret"], clock)
        assert security.verify_second_factor(f" {code[:3]} {code[3:]} ", "10.0.0.1").ok

    def test_locked_client_gets_no_code_check(self, two_step, account, clock):
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("10.0.0.9")
        result = security.verify_second_factor(_code(two_step["secret"], clock), "10.0.0.9")
        assert result.locked and not result.ok
        assert "last_step" in _record(account)["totp"]  # from enabling, unchanged
        assert security.verify_second_factor(_code(two_step["secret"], clock), "10.0.0.1").ok


class TestBackupCodes:
    def test_a_backup_code_signs_in_once(self, two_step, client, account, events):
        code = two_step["backup"][0]
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        assert _post(browser, "/api/login/2fa", {"code": code}).status_code == 200
        assert len(_record(account)["totp"]["backup_codes"]) == 9
        assert ("BACKUP_CODE_USED", "admin", "127.0.0.1", "purpose=login remaining=9") in events
        again = _fresh_browser(client)
        _start_sign_in(again)
        assert _post(again, "/api/login/2fa", {"code": code}).status_code == 401
        assert code not in repr(events)

    @pytest.mark.parametrize(
        "variant",
        [
            lambda c: c.upper(),
            lambda c: c.replace("-", ""),
            lambda c: c.replace("-", " "),
            lambda c: f"  {c}  ",
            lambda c: c.replace("0", "o").replace("1", "l"),
        ],
    )
    def test_typing_variants_are_accepted(self, two_step, account, variant):
        assert security.verify_second_factor(variant(two_step["backup"][1]), "10.0.0.1").ok

    def test_a_made_up_backup_code_is_wrong(self, two_step, account):
        result = security.verify_second_factor("abcde-fghjk", "10.0.0.1")
        assert result.code_wrong
        assert len(_record(account)["totp"]["backup_codes"]) == 10

    def test_new_backup_codes(self, two_step, signed_in, account, clock, events):
        resp = _post(
            signed_in,
            "/api/2fa/backup-codes",
            {"current_password": PASSWORD, "code": _code(two_step["secret"], clock)},
        )
        assert resp.status_code == 200
        new = resp.get_json()["backup_codes"]
        assert len(new) == 10 and not set(new) & set(two_step["backup"])
        assert ("BACKUP_CODES_REPLACED", "admin", "127.0.0.1") in events
        assert not security.verify_second_factor(two_step["backup"][2], "10.0.0.1").ok
        assert security.verify_second_factor(new[0], "10.0.0.1").ok

    def test_new_backup_codes_need_password_and_code(self, two_step, signed_in, account):
        resp = _post(signed_in, "/api/2fa/backup-codes", {"current_password": PASSWORD})
        assert resp.status_code == 403
        body = resp.get_json()
        assert body["reauth_required"] is True and body["totp_required"] is True
        assert _record(account)["failed_by_device"] == {}


# ---------------------------------------------------------------------------
# Re-checks with two-step sign-in on
# ---------------------------------------------------------------------------


class TestReauth:
    @pytest.fixture
    def config(self, tmp_path, monkeypatch):
        path = tmp_path / "config.env"
        path.write_text("BIND_AUTH_ENABLED=true\nBIND_IP_FILTER=true\n")
        monkeypatch.setattr("src.rss_server.config_manager", ConfigManager(str(path)))
        monkeypatch.setattr("src.rss_server.live_config", LiveConfig(str(path), env={}))
        return path

    def test_settings_switch_off_needs_the_code(self, two_step, signed_in, account, clock, config):
        payload = {"BIND_IP_FILTER": "false", "current_password": PASSWORD}
        resp = _post(signed_in, "/api/settings", payload)
        assert resp.status_code == 403
        assert resp.get_json()["totp_required"] is True
        assert resp.get_json()["reauth_required"] is True
        assert _record(account)["failed_by_device"] == {}  # nothing checked yet

        resp = _post(signed_in, "/api/settings", {**payload, "totp_code": "000000"})
        assert resp.status_code == 403
        assert resp.get_json()["message"] == "Wrong code. Nothing was saved."
        assert "BIND_IP_FILTER=true" in config.read_text()
        assert sum(e["count"] for e in _record(account)["failed_by_device"].values()) == 1

        code = _code(two_step["secret"], clock)
        resp = _post(signed_in, "/api/settings", {**payload, "totp_code": code})
        assert resp.status_code == 200
        text = config.read_text()
        assert "BIND_IP_FILTER=false" in text and code not in text and "totp_code" not in text
        assert _record(account)["failed_by_device"] == {}

    def test_settings_wrong_password_with_code(self, two_step, signed_in, clock, config, events):
        resp = _post(
            signed_in,
            "/api/settings",
            {
                "BIND_IP_FILTER": "false",
                "current_password": WRONG,
                "totp_code": _code(two_step["secret"], clock),
            },
        )
        assert resp.status_code == 403
        assert resp.get_json()["message"] == "Wrong password. Nothing was saved."
        assert events[-1][0] == "REAUTH_FAILED"

    def test_password_change_needs_the_code(self, two_step, signed_in, account, clock):
        payload = {
            "current_password": PASSWORD,
            "new_password": "NewSecure2@Staple",
            "confirm_new_password": "NewSecure2@Staple",
        }
        resp = _post(signed_in, "/api/settings/password", payload)
        assert resp.status_code == 403
        assert resp.get_json()["totp_required"] is True
        resp = _post(signed_in, "/api/settings/password", {**payload, "totp_code": "000000"})
        assert resp.status_code == 400
        assert resp.get_json()["message"] == security.WRONG_CODE_MESSAGE
        assert security.check_password("admin", PASSWORD, "10.0.0.5").ok
        code = _code(two_step["secret"], clock)
        resp = _post(signed_in, "/api/settings/password", {**payload, "totp_code": code})
        assert resp.status_code == 200
        assert security.check_password("admin", "NewSecure2@Staple", "10.0.0.5").ok
        # Two-step sign-in stays on after a password change.
        assert _record(account)["totp"]["enabled"] is True

    def test_password_change_with_a_backup_code(self, two_step, signed_in, account):
        resp = _post(
            signed_in,
            "/api/settings/password",
            {
                "current_password": PASSWORD,
                "new_password": "NewSecure2@Staple",
                "confirm_new_password": "NewSecure2@Staple",
                "totp_code": two_step["backup"][3],
            },
        )
        assert resp.status_code == 200
        assert len(_record(account)["totp"]["backup_codes"]) == 9

    def test_password_change_without_current_password(self, signed_in, account):
        ok, message, status = security.change_password("", "NewSecure2@Staple", "10.0.0.1")
        assert (ok, status) == (False, 400)
        assert message == "Enter your current password."
        assert _record(account)["failed_attempts"] == 0

    def test_disable_with_password_and_code(self, two_step, signed_in, account, clock, events):
        resp = _post(signed_in, "/api/2fa/disable", {"current_password": PASSWORD})
        assert resp.status_code == 403 and resp.get_json()["totp_required"] is True
        resp = _post(signed_in, "/api/2fa/disable", {"current_password": PASSWORD, "code": "1"})
        assert resp.status_code == 403
        assert _record(account)["totp"]["enabled"] is True
        resp = _post(
            signed_in,
            "/api/2fa/disable",
            {"current_password": PASSWORD, "code": _code(two_step["secret"], clock)},
        )
        assert resp.status_code == 200
        assert _record(account)["totp"] == {"enabled": False}
        assert ("TOTP_DISABLED", "admin", "127.0.0.1") in events
        assert signed_in.get("/api/me").get_json()["totp_enabled"] is False
        # Signing in is one step again.
        resp = _login(_fresh_browser(signed_in))
        assert resp.get_json() == {"ok": True}

    def test_disable_with_a_backup_code(self, two_step, signed_in, account):
        resp = _post(
            signed_in,
            "/api/2fa/disable",
            {"current_password": PASSWORD, "code": two_step["backup"][4]},
        )
        assert resp.status_code == 200

    def test_disable_with_wrong_password_and_right_code(self, two_step, signed_in, clock, account):
        resp = _post(
            signed_in,
            "/api/2fa/disable",
            {"current_password": WRONG, "code": _code(two_step["secret"], clock)},
        )
        assert resp.status_code == 403
        assert _record(account)["totp"]["enabled"] is True
        # The code was not used up by the refused request.
        assert security.verify_second_factor(_code(two_step["secret"], clock), "10.0.0.1").ok

    def test_locked_reauth_is_429(self, two_step, signed_in, account, clock):
        device_id = signed_in.get_cookie(security.DEVICE_COOKIE).value.split(".")[0]
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("127.0.0.1", device_id=device_id)
        resp = _post(
            signed_in,
            "/api/2fa/disable",
            {"current_password": PASSWORD, "code": _code(two_step["secret"], clock)},
        )
        assert resp.status_code == 429


# ---------------------------------------------------------------------------
# Secrets and stored state
# ---------------------------------------------------------------------------


def test_nothing_secret_is_logged(client, account, clock, events, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    assert _login(client).status_code == 200
    secret = _post(client, "/api/2fa/setup", {"current_password": PASSWORD}).get_json()["secret"]
    backup = _post(client, "/api/2fa/enable", {"code": _code(secret, clock)}).get_json()[
        "backup_codes"
    ]
    clock.advance(seconds=30)
    browser = _fresh_browser(client)
    _start_sign_in(browser)
    _post(browser, "/api/login/2fa", {"code": "000000"})
    _post(browser, "/api/login/2fa", {"code": backup[0]})
    record = _record(account)
    device_secret = browser.get_cookie(security.DEVICE_COOKIE).value.split(".")[1]
    logged = repr(events) + caplog.text
    for value in [secret, PASSWORD, device_secret, *backup, *record["sessions"]]:
        assert value not in logged
    listed = client.get("/api/sessions").get_data(as_text=True)
    for value in [secret, device_secret, *record["sessions"]]:
        assert value not in listed


def test_two_step_on_without_secret_fails_closed(account):
    record = _record(account)
    record["totp"] = {"enabled": True}
    account.write_text(json.dumps(record))
    assert security.load_credentials() == {}
    assert not security.check_password("admin", PASSWORD, "10.0.0.1").ok


@pytest.mark.parametrize(
    "totp",
    [
        {"enabled": False, "secret": 5},
        {"enabled": False, "last_step": "1"},
        {"enabled": False, "backup_codes": "x"},
        {"enabled": False, "backup_codes": [1]},
    ],
)
def test_malformed_totp_fields_fail_closed(account, totp):
    record = _record(account)
    record["totp"] = totp
    account.write_text(json.dumps(record))
    assert security.load_credentials() == {}


def test_backup_code_alphabet_has_50_bits():
    import math

    assert len(security._BACKUP_ALPHABET) == 32
    assert 10 * math.log2(len(set(security._BACKUP_ALPHABET))) >= 50
    assert not set("ilou") & set(security._BACKUP_ALPHABET)


class TestSecondStepFromTheCheckedRecord:
    """The second step is decided from the record the password was checked against."""

    def test_failed_second_read_does_not_skip_the_code(self, client, two_step, monkeypatch):
        browser = _fresh_browser(client)
        with monkeypatch.context() as patch:
            # Every read the web routes make fails; the password check reads its own.
            patch.setattr("src.rss_server.load_credentials", lambda: {})
            resp = _login(browser)
        assert resp.status_code == 200
        assert resp.get_json() == {"ok": True, "two_factor_required": True}
        me = browser.get("/api/me").get_json()
        assert me["authenticated"] is False

    def test_check_password_reports_two_step(self, two_step):
        result = security.check_password("admin", PASSWORD, "10.0.0.1")
        assert result.ok and result.totp_required

    def test_start_session_refuses_without_the_second_step(self, two_step, account):
        binding = security.session_version(security.load_credentials())
        before = set(_record(account)["sessions"])
        assert security.start_session("10.0.0.1", "ua", binding) is None
        assert set(_record(account)["sessions"]) == before
        started = security.start_session("10.0.0.1", "ua", binding, second_factor_done=True)
        assert started is not None

    def test_reauth_needs_the_code_when_the_first_read_missed_it(self, two_step, monkeypatch):
        real = security.load_credentials
        calls = {"n": 0}

        def first_read_says_off():
            calls["n"] += 1
            creds = real()
            if calls["n"] == 1:
                creds = dict(creds, totp={"enabled": False})
            return creds

        monkeypatch.setattr(security, "load_credentials", first_read_says_off)
        result = security.reauthenticate(PASSWORD, None, "10.0.0.1", "settings")
        assert not result.ok
        assert result.missing and result.totp_required


class TestAccountFileNotWritable:
    """A full disk or read-only folder never allows uncounted guesses or shows a right password."""

    @pytest.fixture
    def unwritable(self, monkeypatch, caplog):
        monkeypatch.setattr(security, "_not_writable_logged", False, raising=False)
        monkeypatch.setattr(security, "_save_credentials_raw", lambda *a, **k: False)
        caplog.set_level("ERROR", logger="BIND.security")
        return caplog

    @staticmethod
    def _answer(resp):
        return resp.status_code, resp.get_json(), resp.headers.get_all("Set-Cookie")

    def test_wrong_and_right_password_answer_alike(self, client, account, unwritable):
        wrong = [self._answer(_login(client, WRONG)) for _ in range(12)]
        right = self._answer(_login(client))
        assert all(answer == wrong[0] for answer in wrong)
        assert right == wrong[0]
        assert right[0] == 503 and right[1]["message"] == security.BUSY_MESSAGE
        errors = [r for r in unwritable.records if "cannot be saved" in r.getMessage()]
        assert len(errors) == 1
        assert client.get("/api/me").get_json()["authenticated"] is False

    def test_right_password_with_two_step_answers_busy(self, client, two_step, unwritable):
        browser = _fresh_browser(client)
        wrong = self._answer(_login(browser, WRONG))
        right = self._answer(_login(browser))
        assert right == wrong and right[0] == 503

    def test_code_step_answers_busy(self, client, two_step, clock, monkeypatch):
        browser = _fresh_browser(client)
        _start_sign_in(browser)
        monkeypatch.setattr(security, "_save_credentials_raw", lambda *a, **k: False)
        wrong = _post(browser, "/api/login/2fa", {"code": "000000"})
        right = _post(browser, "/api/login/2fa", {"code": _code(two_step["secret"], clock)})
        assert wrong.status_code == right.status_code == 503
        assert wrong.get_json() == right.get_json()

    def test_reauth_answers_busy(self, signed_in, unwritable):
        wrong = _post(signed_in, "/api/2fa/setup", {"current_password": WRONG})
        right = _post(signed_in, "/api/2fa/setup", {"current_password": PASSWORD})
        assert wrong.status_code == right.status_code == 503
        assert wrong.get_json() == right.get_json()

    def test_record_failed_login_reports_the_save(self, account, unwritable):
        assert security.record_failed_login("10.0.0.1") is False
