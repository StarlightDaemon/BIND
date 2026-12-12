"""BIND_ALLOWED_IPS / BIND_TRUSTED_PROXIES are honoured from config.env.

Precedence (LiveConfig.get_admin): process environment, then config.env in the
data folder, then the built-in default.
"""

from unittest.mock import MagicMock

import pytest
import src.security as sec
from src.config_manager import ConfigManager, LiveConfig

KEYS = ("BIND_ALLOWED_IPS", "BIND_TRUSTED_PROXIES")


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """LiveConfig on a temp config.env, wired into src.security, with no env vars."""
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "config.env"
    live = LiveConfig(str(path), env={})
    monkeypatch.setattr(sec, "live_config", live)
    return path, live


def _write(path, **values):
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()))


def _req(peer, xff=""):
    req = MagicMock()
    req.remote_addr = peer
    req.headers = {"X-Forwarded-For": xff} if xff else {}
    return req


class TestGetAdmin:
    def test_missing_file_gives_empty(self, cfg):
        _, live = cfg
        assert live.get_admin("BIND_ALLOWED_IPS") == ""

    def test_file_value_used_when_env_unset(self, cfg):
        path, live = cfg
        _write(path, BIND_ALLOWED_IPS="192.168.1.0/24")
        assert live.get_admin("BIND_ALLOWED_IPS") == "192.168.1.0/24"

    def test_env_wins_over_file(self, cfg, monkeypatch):
        path, live = cfg
        _write(path, BIND_ALLOWED_IPS="192.168.1.0/24")
        monkeypatch.setenv("BIND_ALLOWED_IPS", "10.0.0.0/8")
        assert live.get_admin("BIND_ALLOWED_IPS") == "10.0.0.0/8"

    def test_blank_env_falls_back_to_file(self, cfg, monkeypatch):
        path, live = cfg
        _write(path, BIND_ALLOWED_IPS="192.168.1.0/24")
        monkeypatch.setenv("BIND_ALLOWED_IPS", "  ")
        assert live.get_admin("BIND_ALLOWED_IPS") == "192.168.1.0/24"

    def test_file_edit_picked_up_without_restart(self, cfg):
        path, live = cfg
        _write(path, BIND_ALLOWED_IPS="192.168.1.0/24")
        assert live.get_admin("BIND_ALLOWED_IPS") == "192.168.1.0/24"
        _write(path, BIND_ALLOWED_IPS="192.168.10.0/24,10.0.0.0/8")
        assert live.get_admin("BIND_ALLOWED_IPS") == "192.168.10.0/24,10.0.0.0/8"


class TestAllowlistFromFile:
    def test_file_restricts_allowlist(self, cfg):
        path, _ = cfg
        _write(path, BIND_ALLOWED_IPS="192.168.1.0/24")
        assert sec.is_ip_allowed("192.168.1.5") is True
        # Outside the configured range, though inside the private defaults.
        assert sec.is_ip_allowed("10.9.9.9") is False

    def test_defaults_without_file_or_env(self, cfg):
        assert sec.get_allowed_networks() == sec.DEFAULT_ALLOWED_NETWORKS
        assert sec.is_ip_allowed("10.9.9.9") is True

    def test_env_overrides_file(self, cfg, monkeypatch):
        path, _ = cfg
        _write(path, BIND_ALLOWED_IPS="192.168.1.0/24")
        monkeypatch.setenv("BIND_ALLOWED_IPS", "10.0.0.0/8")
        assert sec.is_ip_allowed("10.9.9.9") is True
        assert sec.is_ip_allowed("192.168.1.5") is False


class TestTrustedProxiesFromFile:
    def test_container_proxy_trusted_via_file(self, cfg):
        path, _ = cfg
        _write(path, BIND_TRUSTED_PROXIES="172.18.0.0/16")
        assert sec.get_client_ip(_req("172.18.0.5", xff="203.0.113.7")) == "203.0.113.7"

    def test_untrusted_without_file(self, cfg):
        # Default loopback-only trust: a container peer's XFF is ignored.
        assert sec.get_client_ip(_req("172.18.0.5", xff="203.0.113.7")) == "172.18.0.5"

    def test_env_overrides_file(self, cfg, monkeypatch):
        path, _ = cfg
        _write(path, BIND_TRUSTED_PROXIES="172.18.0.0/16")
        monkeypatch.setenv("BIND_TRUSTED_PROXIES", "127.0.0.1/32")
        assert sec.get_client_ip(_req("172.18.0.5", xff="203.0.113.7")) == "172.18.0.5"


class TestSettingsUiCannotChangeAdminKeys:
    def test_ui_save_preserves_and_ignores_admin_keys(self, tmp_path):
        path = tmp_path / "config.env"
        _write(path, BIND_ALLOWED_IPS="192.168.1.0/24", BIND_TRUSTED_PROXIES="172.18.0.0/16")
        manager = ConfigManager(str(path))
        ok, msg = manager.write_config({"SCRAPE_INTERVAL": "120", "BIND_ALLOWED_IPS": "0.0.0.0/0"})
        assert ok, msg
        assert manager.read_admin_config() == {
            "BIND_ALLOWED_IPS": "192.168.1.0/24",
            "BIND_TRUSTED_PROXIES": "172.18.0.0/16",
        }
        # Not exposed through the Settings view of the file.
        assert "BIND_ALLOWED_IPS" not in manager.read_config()
