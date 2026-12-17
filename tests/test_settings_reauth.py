"""Turning off sign-in or the IP filter on the Settings page needs the password."""

import json

import pytest
from src import security
from src.config_manager import ConfigManager, LiveConfig

PASSWORD = "Secure1!Staple"


@pytest.fixture
def events(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr(security, "log_security_event", lambda *args: seen.append(args))
    monkeypatch.setattr("src.rss_server.log_security_event", lambda *args: seen.append(args))
    return seen


@pytest.fixture
def setup(client, tmp_path, monkeypatch, events):
    """A signed-in browser, a real account and a private config.env."""
    creds = tmp_path / "credentials.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(creds))
    monkeypatch.setattr("src.rss_server.is_setup_complete", security.is_setup_complete)
    assert security.save_credentials("admin", PASSWORD)[0]
    config = tmp_path / "config.env"
    config.write_text("BIND_AUTH_ENABLED=true\nBIND_IP_FILTER=true\n")
    monkeypatch.setattr("src.rss_server.config_manager", ConfigManager(str(config)))
    live = LiveConfig(str(config), env={})
    monkeypatch.setattr("src.rss_server.live_config", live)
    csrf = client.get("/api/csrf-token").get_json()["csrf_token"]
    resp = client.post(
        "/api/login",
        json={"username": "admin", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    # Without the trusted-device cookie, so the address's lockout bucket
    # applies (devices: tests/test_trusted_devices.py).
    client.delete_cookie("bind_device")
    events.clear()
    return {"client": client, "creds": creds, "config": config, "live": live}


def _save(setup, payload):
    browser = setup["client"]
    csrf = browser.get("/api/csrf-token").get_json()["csrf_token"]
    return browser.post("/api/settings", json=payload, headers={"X-CSRF-Token": csrf})


def _failures(setup):
    return json.loads(setup["creds"].read_text())["failed_attempts"]


@pytest.mark.parametrize("key", ["BIND_AUTH_ENABLED", "BIND_IP_FILTER"])
class TestSwitchingOff:
    def test_without_password_is_refused(self, setup, key):
        before = setup["config"].read_text()
        resp = _save(setup, {key: "false", "ABB_URL": "http://changed.example"})
        assert resp.status_code == 403
        body = resp.get_json()
        assert body["ok"] is False
        assert body["reauth_required"] is True
        assert body["totp_required"] is False
        assert "password" in body["message"]
        assert setup["config"].read_text() == before
        assert _failures(setup) == 0

    def test_wrong_password_is_refused_and_counted(self, setup, events, key):
        before = setup["config"].read_text()
        resp = _save(setup, {key: "false", "current_password": "WrongPass1!"})
        assert resp.status_code == 403
        assert resp.get_json()["reauth_required"] is True
        assert setup["config"].read_text() == before
        assert _failures(setup) == 1
        assert events[0][0] == "REAUTH_FAILED"
        assert "purpose=settings" in events[0][3]

    def test_right_password_saves_and_logs(self, setup, events, key):
        resp = _save(setup, {key: "false", "current_password": PASSWORD})
        assert resp.status_code == 200
        text = setup["config"].read_text()
        assert f"{key}=false" in text
        assert PASSWORD not in text
        assert "current_password" not in text
        expected = "AUTH_DISABLED" if key == "BIND_AUTH_ENABLED" else "IP_FILTER_DISABLED"
        assert (expected, "admin", "127.0.0.1") in events

    def test_upper_case_false_counts_as_off(self, setup, key):
        assert _save(setup, {key: "FALSE"}).status_code == 403

    def test_locked_client_gets_429(self, setup, key):
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("127.0.0.1")
        resp = _save(setup, {key: "false", "current_password": PASSWORD})
        assert resp.status_code == 429
        assert resp.get_json()["reauth_required"] is True
        assert f"{key}=true" in setup["config"].read_text()

    def test_switching_back_on_needs_no_password_and_is_logged(self, setup, events, key):
        setup["config"].write_text(f"{key}=false\n")
        resp = _save(setup, {key: "true"})
        assert resp.status_code == 200
        expected = "AUTH_ENABLED" if key == "BIND_AUTH_ENABLED" else "IP_FILTER_ENABLED"
        assert (expected, "admin", "127.0.0.1") in events

    def test_already_off_needs_no_password(self, setup, events, key):
        setup["config"].write_text(f"{key}=false\n")
        assert _save(setup, {key: "false", "ABB_URL": "http://x.example"}).status_code == 200
        assert not any(e[0].endswith(("_DISABLED", "_ENABLED")) for e in events)

    def test_pinned_key_needs_no_password(self, setup, monkeypatch, key):
        monkeypatch.setitem(setup["live"].env_snapshot, key, "true")
        resp = _save(setup, {key: "false"})
        assert resp.status_code == 200
        assert resp.get_json()["message"].startswith("Nothing was changed")

    def test_unreadable_account_fails_closed(self, setup, key):
        setup["creds"].write_text("{broken")
        # The session cannot be checked against it either: refused at once.
        resp = _save(setup, {key: "false", "current_password": PASSWORD})
        assert resp.status_code == 401
        assert f"{key}=true" in setup["config"].read_text()


def test_other_settings_need_no_password(setup):
    assert (
        _save(setup, {"ABB_URL": "http://x.example", "BIND_IP_FILTER": "true"}).status_code == 200
    )


def test_both_off_in_one_save(setup, events):
    resp = _save(
        setup,
        {"BIND_AUTH_ENABLED": "false", "BIND_IP_FILTER": "false", "current_password": PASSWORD},
    )
    assert resp.status_code == 200
    names = [e[0] for e in events]
    assert "AUTH_DISABLED" in names and "IP_FILTER_DISABLED" in names


def test_no_account_needs_no_password(setup, monkeypatch):
    monkeypatch.setattr("src.rss_server.is_setup_complete", lambda: False)
    monkeypatch.setitem(setup["live"].env_snapshot, "BIND_AUTH_ENABLED", "false")
    assert _save(setup, {"BIND_IP_FILTER": "false"}).status_code == 200


def test_unreadable_account_with_sign_in_off_fails_closed(setup, monkeypatch):
    monkeypatch.setitem(setup["live"].env_snapshot, "BIND_AUTH_ENABLED", "false")
    setup["creds"].write_text("{broken")
    resp = _save(setup, {"BIND_IP_FILTER": "false", "current_password": PASSWORD})
    assert resp.status_code == 403
    assert "BIND_IP_FILTER=true" in setup["config"].read_text()


def test_non_string_password_is_400(setup):
    resp = _save(setup, {"BIND_IP_FILTER": "false", "current_password": ["x"]})
    assert resp.status_code == 400
