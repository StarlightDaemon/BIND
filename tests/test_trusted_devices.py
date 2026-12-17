"""The trusted-device cookie: its own lockout bucket for a browser that signed in before."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest
from src import security

PASSWORD = "Secure1!Staple"
WRONG = "WrongPass1!xx"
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


def _post(browser, path, payload=None):
    csrf = browser.get("/api/csrf-token").get_json()["csrf_token"]
    return browser.post(path, json=payload or {}, headers={"X-CSRF-Token": csrf})


def _login(browser, password=PASSWORD):
    return _post(browser, "/api/login", {"username": "admin", "password": password})


def _device_cookie(browser):
    cookie = browser.get_cookie(security.DEVICE_COOKIE)
    return cookie.value if cookie else None


def _trusted_browser(client, account):
    """A browser that signed in once and then signed out: it holds a device cookie."""
    assert _login(client).status_code == 200
    assert _post(client, "/api/logout").status_code == 200
    value = _device_cookie(client)
    assert value
    return value.split(".")[0]


class TestCookie:
    def test_sign_in_sets_the_cookie(self, client, account, events):
        resp = _login(client)
        assert resp.status_code == 200
        header = next(
            h
            for h in resp.headers.getlist("Set-Cookie")
            if h.startswith(security.DEVICE_COOKIE + "=")
        )
        assert "HttpOnly" in header
        assert "SameSite=Strict" in header
        assert "Path=/" in header
        assert f"Max-Age={90 * 24 * 3600}" in header
        assert "Secure" not in header
        device_id, secret = _device_cookie(client).split(".")
        assert len(device_id) == 16 and int(device_id, 16) >= 0
        stored = _record(account)["trusted_devices"][device_id]
        assert stored["secret_hash"] == hashlib.sha256(secret.encode()).hexdigest()
        assert secret not in account.read_text()
        assert set(stored) == {"secret_hash", "created_at", "last_used_at", "user_agent", "ip"}
        assert ("DEVICE_TRUSTED", "admin", "127.0.0.1", f"device={device_id}") in events
        assert secret not in repr(events)

    def test_secure_follows_the_session_cookie_setting(self, client, account, monkeypatch):
        monkeypatch.setitem(client.application.config, "SESSION_COOKIE_SECURE", True)
        resp = _login(client)
        header = next(
            h
            for h in resp.headers.getlist("Set-Cookie")
            if h.startswith(security.DEVICE_COOKIE + "=")
        )
        assert "Secure" in header

    def test_valid_cookie_is_kept_and_refreshed(self, client, account, clock, events):
        device_id = _trusted_browser(client, account)
        value = _device_cookie(client)
        events.clear()
        clock.advance(days=10)
        resp = _login(client)
        assert resp.status_code == 200
        assert _device_cookie(client) == value
        assert any(h.startswith(f"bind_device={value}") for h in resp.headers.getlist("Set-Cookie"))
        record = _record(account)
        assert list(record["trusted_devices"]) == [device_id]
        assert security._parse_time(record["trusted_devices"][device_id]["last_used_at"]) == (
            clock.now
        )
        assert not any(e[0] == "DEVICE_TRUSTED" for e in events)
        session_entry = next(iter(record["sessions"].values()))
        assert session_entry["device"] == device_id

    def test_wrong_secret_counts_as_no_cookie(self, client, account):
        device_id = _trusted_browser(client, account)
        client.set_cookie(security.DEVICE_COOKIE, f"{device_id}.{'x' * 43}")
        assert _login(client, WRONG).status_code == 401
        record = _record(account)
        assert record["failed_by_ip"]["127.0.0.1"]["count"] == 1
        assert record["failed_by_device"] == {}
        assert _login(client).status_code == 200
        assert _device_cookie(client).split(".")[0] != device_id
        assert len(_record(account)["trusted_devices"]) == 2


class TestTrustedDeviceId:
    @pytest.fixture
    def device(self, account):
        binding = security.session_version(_record(account))
        started = security.start_session("10.0.0.1", "ua", binding)
        return started.device_cookie

    def test_valid_cookie(self, account, device):
        assert security.trusted_device_id(_record(account), device) == device.split(".")[0]

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda v: None,
            lambda v: 42,
            lambda v: "",
            lambda v: v.split(".")[0],
            lambda v: v + "x",
            lambda v: v[:-1] + ("A" if v[-1] != "A" else "B"),
            lambda v: "0123456789abcdef." + v.split(".")[1],
            lambda v: v.upper(),
            lambda v: v.replace(".", ".."),
            lambda v: v + "." * 200,
            lambda v: v.split(".")[0] + ".short",
        ],
    )
    def test_bad_cookies_are_no_cookie(self, account, device, mutate):
        assert security.trusted_device_id(_record(account), mutate(device)) is None

    def test_compared_in_constant_time(self, account, device, monkeypatch):
        calls = []
        original = security.hmac.compare_digest
        monkeypatch.setattr(
            security.hmac,
            "compare_digest",
            lambda a, b: calls.append((a, b)) or original(a, b),
        )
        device_id, secret = device.split(".")
        assert security.trusted_device_id(_record(account), device) == device_id
        digest = hashlib.sha256(secret.encode()).hexdigest()
        assert (digest, digest) in calls
        calls.clear()
        # An unknown id still costs a comparison, against a dummy hash.
        assert security.trusted_device_id(_record(account), f"{'f' * 16}.{secret}") is None
        assert calls

    def test_unused_for_90_days_is_no_cookie(self, account, device, clock):
        clock.advance(days=security.DEVICE_DAYS)
        assert security.trusted_device_id(_record(account), device) is None


class TestLockoutBucket:
    def test_locked_address_with_device_cookie_can_sign_in(self, client, account):
        _trusted_browser(client, account)
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("127.0.0.1")
        stranger = client.application.test_client()
        assert _login(stranger).status_code == 429
        assert _login(client).status_code == 200
        assert client.get("/api/settings").status_code == 200

    def test_account_wide_lock_does_not_block_a_trusted_device(self, client, account):
        _trusted_browser(client, account)
        for n in range(security.GLOBAL_MAX_FAILED_ATTEMPTS):
            security.record_failed_login(f"10.0.0.{n}")
        assert security.is_account_locked()[0]
        assert _login(client.application.test_client()).status_code == 429
        assert _login(client).status_code == 200

    def test_device_is_limited_to_five_tries(self, client, account, events):
        device_id = _trusted_browser(client, account)
        codes = [_login(client, WRONG).status_code for _ in range(security.MAX_FAILED_ATTEMPTS)]
        assert codes == [401] * (security.MAX_FAILED_ATTEMPTS - 1) + [429]
        # Locked: even the right password is refused on this device.
        assert _login(client, PASSWORD).status_code == 429
        record = _record(account)
        assert record["failed_by_device"][device_id]["count"] == security.MAX_FAILED_ATTEMPTS
        # The device's failures did not touch the address or the account-wide count.
        assert record["failed_by_ip"] == {}
        assert record["failed_attempts"] == 0
        assert _login(client.application.test_client()).status_code == 200
        assert ("ACCOUNT_LOCKED", "admin", "127.0.0.1", "scope=device duration=15min") in events

    def test_device_lock_expires(self, client, account, clock):
        _trusted_browser(client, account)
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            _login(client, WRONG)
        clock.advance(minutes=security.LOCKOUT_DURATION_MINUTES + 1)
        assert _login(client).status_code == 200

    def test_failed_sign_in_names_the_device(self, client, account, events):
        device_id = _trusted_browser(client, account)
        events.clear()
        _login(client, WRONG)
        assert events[0][0] == "LOGIN_FAILED"
        assert f"device={device_id}" in events[0][3]
        assert "attempt=1" in events[0][3]

    def test_right_password_clears_only_the_device_bucket(self, client, account):
        device_id = _trusted_browser(client, account)
        security.record_failed_login("127.0.0.1")
        _login(client, WRONG)
        assert _login(client).status_code == 200
        record = _record(account)
        assert device_id not in record["failed_by_device"]
        assert record["failed_by_ip"]["127.0.0.1"]["count"] == 1
        assert record["failed_attempts"] == 1

    def test_settings_reauth_uses_the_device_bucket(self, client, account, set_live_flag):
        device_id = _trusted_browser(client, account)
        assert _login(client).status_code == 200
        resp = _post(
            client, "/api/settings", {"BIND_IP_FILTER": "false", "current_password": WRONG}
        )
        assert resp.status_code == 403
        record = _record(account)
        assert record["failed_by_device"][device_id]["count"] == 1
        assert record["failed_by_ip"] == {}

    def test_password_check_ignores_unknown_device_id(self, account):
        result = security.check_password("admin", WRONG, "10.0.0.1", device_id="f" * 16)
        assert not result.ok
        assert _record(account)["failed_by_ip"]["10.0.0.1"]["count"] == 1


class TestForgetting:
    def test_plain_sign_out_keeps_the_device(self, client, account):
        device_id = _trusted_browser(client, account)
        assert device_id in _record(account)["trusted_devices"]

    def test_revoking_its_session_forgets_the_device(self, client, account, events):
        other = client.application.test_client()
        assert _login(other).status_code == 200
        other_device = _device_cookie(other).split(".")[0]
        assert _login(client).status_code == 200
        target = next(
            s for s in client.get("/api/sessions").get_json()["sessions"] if not s["current"]
        )
        assert _post(client, f"/api/sessions/{target['id']}/revoke").status_code == 200
        assert other_device not in _record(account)["trusted_devices"]
        assert ("DEVICE_FORGOTTEN", "admin", "127.0.0.1", f"device={other_device}") in events
        # Its cookie now counts as no cookie: the address's bucket applies.
        _login(other, WRONG)
        assert _record(account)["failed_by_ip"]["127.0.0.1"]["count"] == 1

    def test_revoking_a_device_ends_all_its_sessions(self, client, account):
        assert _login(client).status_code == 200
        first = client.get_cookie("session").value
        assert _login(client).status_code == 200  # same browser, second session
        assert len(_record(account)["sessions"]) == 2
        own = client.get("/api/sessions").get_json()["sessions"]
        target = next(s for s in own if not s["current"])
        resp = _post(client, f"/api/sessions/{target['id']}/revoke")
        assert resp.status_code == 200
        assert resp.get_json()["current"] is True
        assert _record(account)["sessions"] == {}
        old = client.application.test_client()
        old.set_cookie("session", first)
        assert old.get("/api/settings").status_code == 401

    def test_sign_out_everywhere_forgets_all_devices(self, client, account):
        _trusted_browser(client, account)
        assert _login(client).status_code == 200
        assert _post(client, "/api/sessions/revoke-all").status_code == 200
        assert _record(account)["trusted_devices"] == {}

    def test_password_change_forgets_all_devices(self, client, account):
        _trusted_browser(client, account)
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
        assert _record(account)["trusted_devices"] == {}


class TestRememberedList:
    def test_remembered_devices_and_forget(self, client, account, events):
        other = client.application.test_client()
        device_id = _trusted_browser(other, account)
        assert _login(client).status_code == 200
        body = client.get("/api/sessions").get_json()
        assert [d["id"] for d in body["remembered"]] == [device_id]
        assert set(body["remembered"][0]) == {
            "id",
            "created_at",
            "last_used_at",
            "user_agent",
            "ip",
        }
        assert "secret" not in json.dumps(body)
        assert _device_cookie(other).split(".")[1] not in json.dumps(body)

        assert _post(client, f"/api/devices/{device_id}/forget").status_code == 200
        assert device_id not in _record(account)["trusted_devices"]
        assert ("DEVICE_FORGOTTEN", "admin", "127.0.0.1", f"device={device_id}") in events
        assert client.get("/api/sessions").get_json()["remembered"] == []
        assert _post(client, f"/api/devices/{device_id}/forget").status_code == 404

    def test_forgetting_a_device_in_use_keeps_its_session(self, client, account):
        assert _login(client).status_code == 200
        device_id = _device_cookie(client).split(".")[0]
        assert client.get("/api/sessions").get_json()["remembered"] == []
        assert _post(client, f"/api/devices/{device_id}/forget").status_code == 200
        assert client.get("/api/settings").status_code == 200
        assert next(iter(_record(account)["sessions"].values()))["device"] is None

    def test_forget_needs_sign_in_on(self, client, account, set_live_flag):
        set_live_flag("BIND_AUTH_ENABLED", "false")
        assert _post(client, "/api/devices/0123456789abcdef/forget").status_code == 400


class TestPruning:
    def test_unused_devices_are_pruned(self, account, clock):
        binding = security.session_version(_record(account))
        old = security.start_session("10.0.0.1", "ua", binding).device_id
        clock.advance(days=security.DEVICE_DAYS)
        new = security.start_session("10.0.0.1", "ua", binding).device_id
        assert list(_record(account)["trusted_devices"]) == [new]
        assert old != new

    def test_at_most_twenty_devices(self, account, clock):
        binding = security.session_version(_record(account))
        ids = []
        for _ in range(security.MAX_TRUSTED_DEVICES + 2):
            clock.advance(seconds=1)
            ids.append(security.start_session("10.0.0.1", "ua", binding).device_id)
        assert set(_record(account)["trusted_devices"]) == set(ids[2:])

    def test_buckets_of_unknown_devices_are_dropped(self, account):
        security.record_failed_login("10.0.0.1", device_id="f" * 16)
        assert _record(account)["failed_by_device"] == {}
