"""Proxy passwords are hidden on the Settings page and kept when it saves."""

import pytest
from src.config_manager import ConfigManager, LiveConfig
from src.proxy_mask import MASK, mask_proxies, unmask_proxies

SECRET = "s3cr3t-pw"


@pytest.fixture
def settings(client, tmp_path, monkeypatch):
    config = tmp_path / "config.env"
    config.write_text(
        "BIND_AUTH_ENABLED=false\n"
        f"BIND_PROXY=socks5://alice:{SECRET}@proxy.lan:1080\n"
        f"BIND_PROXIES=http://bob:{SECRET}x@one.lan:3128, http://plain.lan:8080,"
        "https://carol@two.lan:443\n"
    )
    monkeypatch.setattr("src.rss_server.config_manager", ConfigManager(str(config)))
    monkeypatch.setattr("src.rss_server.live_config", LiveConfig(str(config), env={}))
    return {"client": client, "config": config}


def _save(client, payload):
    csrf = client.get("/api/csrf-token").get_json()["csrf_token"]
    return client.post("/api/settings", json=payload, headers={"X-CSRF-Token": csrf})


def _stored(settings, key):
    for line in settings["config"].read_text().splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1]
    return None


class TestUnits:
    @pytest.mark.parametrize(
        ("value", "masked"),
        [
            ("", ""),
            ("http://proxy.lan:3128", "http://proxy.lan:3128"),
            ("http://user@proxy.lan:3128", "http://user@proxy.lan:3128"),
            ("http://user:pw@proxy.lan:3128", f"http://user:{MASK}@proxy.lan:3128"),
            ("socks5://u:p@ss/w:rd@h:1080", f"socks5://u:{MASK}@h:1080"),
            ("u:pw@h:1080", f"u:{MASK}@h:1080"),
            ("http://u:@h:1", f"http://u:{MASK}@h:1"),
            ("http://a:1@h1, http://b:2@h2", f"http://a:{MASK}@h1,http://b:{MASK}@h2"),
        ],
    )
    def test_mask(self, value, masked):
        assert mask_proxies(value) == masked

    def test_unmask_round_trip(self):
        stored = "socks5://u:p@ss/w:rd@h:1080,http://plain:80"
        assert unmask_proxies(mask_proxies(stored), [stored]) == (stored, "")

    def test_unmask_matches_scheme_user_host_and_port(self):
        stored = ["http://u:pw@h:1"]
        for other in ("https://u:%s@h:1", "http://v:%s@h:1", "http://u:%s@g:1", "http://u:%s@h:2"):
            value, problem = unmask_proxies(other % MASK, stored)
            assert value is None and "Type the password again" in problem
            assert "pw" not in problem
        assert unmask_proxies(f"HTTP://u:{MASK}@H:1", stored)[0] == "http://u:pw@H:1"

    def test_a_new_password_is_kept(self):
        assert unmask_proxies("http://u:new@h:1", ["http://u:old@h:1"]) == ("http://u:new@h:1", "")

    def test_from_either_stored_key(self):
        value, _ = unmask_proxies(f"http://u:{MASK}@h:1", ["", "http://u:pw@h:1"])
        assert value == "http://u:pw@h:1"


class TestApi:
    def test_get_never_shows_a_password(self, settings):
        resp = settings["client"].get("/api/settings")
        assert SECRET not in resp.get_data(as_text=True)
        config = resp.get_json()["config"]
        assert config["BIND_PROXY"] == f"socks5://alice:{MASK}@proxy.lan:1080"
        assert config["BIND_PROXIES"] == (
            f"http://bob:{MASK}@one.lan:3128,http://plain.lan:8080,https://carol@two.lan:443"
        )

    def test_pinned_value_is_masked_too(self, client, tmp_path, monkeypatch):
        config = tmp_path / "config.env"
        config.write_text("BIND_PROXY=\n")
        monkeypatch.setattr("src.rss_server.config_manager", ConfigManager(str(config)))
        live = LiveConfig(
            str(config),
            env={"BIND_PROXY": f"http://u:{SECRET}@h:1", "BIND_AUTH_ENABLED": "false"},
        )
        monkeypatch.setattr("src.rss_server.live_config", live)
        resp = client.get("/api/settings")
        assert resp.status_code == 200
        assert "BIND_PROXY" in resp.get_json()["pinned"]
        assert resp.get_json()["config"]["BIND_PROXY"] == f"http://u:{MASK}@h:1"
        assert SECRET not in resp.get_data(as_text=True)

    def test_saving_the_page_unchanged_keeps_the_passwords(self, settings):
        client = settings["client"]
        config = client.get("/api/settings").get_json()["config"]
        payload = {k: config[k] for k in ("BIND_PROXY", "BIND_PROXIES", "ABB_URL")}
        assert _save(client, payload).status_code == 200
        assert _stored(settings, "BIND_PROXY") == f"socks5://alice:{SECRET}@proxy.lan:1080"
        assert f"http://bob:{SECRET}x@one.lan:3128" in _stored(settings, "BIND_PROXIES")
        assert MASK not in settings["config"].read_text()

    def test_a_typed_password_replaces_the_stored_one(self, settings):
        resp = _save(settings["client"], {"BIND_PROXY": "socks5://alice:fresh@proxy.lan:1080"})
        assert resp.status_code == 200
        assert resp.get_json()["masked_proxies"] == {
            "BIND_PROXY": f"socks5://alice:{MASK}@proxy.lan:1080"
        }
        assert "fresh" not in resp.get_data(as_text=True)
        assert _stored(settings, "BIND_PROXY") == "socks5://alice:fresh@proxy.lan:1080"

    @pytest.mark.parametrize(
        "value",
        [
            f"socks5://alice:{MASK}@attacker.example:1080",  # another host
            f"socks5://alice:{MASK}@proxy.lan:1081",  # another port
            f"http://alice:{MASK}@proxy.lan:1080",  # another scheme
            f"socks5://mallory:{MASK}@proxy.lan:1080",  # another user
        ],
    )
    def test_a_password_cannot_be_moved_to_another_address(self, settings, value):
        before = settings["config"].read_text()
        resp = _save(settings["client"], {"BIND_PROXY": value, "ABB_URL": "http://x.example"})
        assert resp.status_code == 400
        body = resp.get_json()
        assert body["ok"] is False and "Type the password again" in body["message"]
        assert SECRET not in body["message"]
        assert settings["config"].read_text() == before


class TestNoLeakThroughMessages:
    """A refused value never sends a stored proxy password back to the page."""

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("BIND_PROXIES", f"SOCKS5://alice:{MASK}@proxy.lan:1080"),
            ("BIND_PROXIES", f"HTTP://bob:{MASK}@one.lan:3128"),
            ("BIND_PROXY", f"SOCKS5://alice:{MASK}@proxy.lan:1080"),
            ("BIND_PROXIES", f"Socks5://alice:{MASK}@PROXY.lan:1080"),
        ],
    )
    def test_scheme_in_other_case(self, settings, key, value):
        resp = _save(settings["client"], {key: value})
        assert SECRET not in resp.get_data(as_text=True)
        if resp.status_code == 200:
            # Saved with the stored entry's own spelling of the scheme.
            assert _stored(settings, key).split("://")[0].islower()

    def test_unmask_keeps_the_stored_scheme(self):
        stored = "socks5://u:pw@h:1080"
        assert unmask_proxies(f"SOCKS5://u:{MASK}@h:1080", [stored]) == (stored, "")

    def test_validator_message_masks_credentials(self):
        ok, message = ConfigManager()._validate("BIND_PROXIES", "ftp://u:hunter22@h:21")
        assert not ok
        assert "hunter22" not in message and MASK in message
