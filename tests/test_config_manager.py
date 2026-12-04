import subprocess
from unittest.mock import MagicMock, patch

from src.config_manager import ConfigManager


class TestConfigManagerInit:
    def test_bind_db_path_env_sets_config_in_data_dir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("BIND_DB_PATH", str(tmp_path / "data" / "bind.db"))
        monkeypatch.delenv("opt_bind_sentinel", raising=False)
        # Ensure /opt/bind/config.env doesn't exist in this test (it won't in CI)
        cm = ConfigManager()
        assert cm.config_path == str(tmp_path / "data" / "config.env")


class TestReadConfig:
    def test_new_defaults_keys_present(self):
        """All four new keys must appear in DEFAULTS."""
        for key in ("BIND_PROXIES", "BIND_JOB_TIMEOUT", "BIND_IP_FILTER", "BIND_AUTH_ENABLED"):
            assert key in ConfigManager.DEFAULTS

    def test_returns_defaults_when_file_missing(self, tmp_path):
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        config = cm.read_config()
        assert config.keys() == ConfigManager.DEFAULTS.keys()
        for k, v in ConfigManager.DEFAULTS.items():
            assert config[k] == v

    def test_parses_known_keys(self, tmp_path):
        config_file = tmp_path / "config.env"
        config_file.write_text("SCRAPE_INTERVAL=30\nBIND_DB_PATH=custom/bind.db\n")
        cm = ConfigManager(config_path=str(config_file))
        config = cm.read_config()
        assert config["SCRAPE_INTERVAL"] == "30"
        assert config["BIND_DB_PATH"] == "custom/bind.db"

    def test_skips_comments_and_blank_lines(self, tmp_path):
        config_file = tmp_path / "config.env"
        config_file.write_text("# comment\n\nSCRAPE_INTERVAL=45\n")
        cm = ConfigManager(config_path=str(config_file))
        config = cm.read_config()
        assert config["SCRAPE_INTERVAL"] == "45"

    def test_ignores_unknown_keys(self, tmp_path):
        config_file = tmp_path / "config.env"
        config_file.write_text("UNKNOWN_KEY=value\nSCRAPE_INTERVAL=20\n")
        cm = ConfigManager(config_path=str(config_file))
        config = cm.read_config()
        assert config["SCRAPE_INTERVAL"] == "20"
        assert "UNKNOWN_KEY" not in config


class TestWriteConfig:
    def test_validation_failure_returns_false(self, tmp_path):
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        success, msg = cm.write_config({"SCRAPE_INTERVAL": "5"})
        assert success is False
        assert "15" in msg

    def test_success_writes_file_and_returns_true(self, tmp_path):
        config_file = tmp_path / "config.env"
        cm = ConfigManager(config_path=str(config_file))
        success, msg = cm.write_config({"ABB_URL": "http://example.com", "SCRAPE_INTERVAL": "30"})
        assert success is True
        assert msg == "Configuration saved successfully."
        content = config_file.read_text()
        assert "SCRAPE_INTERVAL=30" in content
        assert "ABB_URL=http://example.com" in content

    def test_oserror_on_write_returns_false(self, tmp_path):
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        with patch("tempfile.mkstemp", side_effect=OSError("disk full")):
            success, msg = cm.write_config({"SCRAPE_INTERVAL": "30"})
            assert success is False
            assert "disk full" in msg


class TestValidate:
    def test_integer_in_range(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("SCRAPE_INTERVAL", "60")
        assert is_valid is True
        assert msg == ""

    def test_integer_below_min(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("SCRAPE_INTERVAL", "5")
        assert is_valid is False
        assert "15" in msg

    def test_integer_above_max(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("SCRAPE_INTERVAL", "9999")
        assert is_valid is False
        assert "must be between" in msg

    def test_integer_non_numeric(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("SCRAPE_INTERVAL", "abc")
        assert is_valid is False
        assert "integer" in msg

    def test_url_empty(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("ABB_URL", "")
        assert is_valid is False
        assert "empty" in msg

    def test_url_valid_https(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("ABB_URL", "https://example.com")
        assert is_valid is True
        assert msg == ""

    def test_url_missing_scheme(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("ABB_URL", "example.com")
        assert is_valid is False
        assert "must be a valid HTTP/HTTPS URL" in msg

    def test_url_optional_empty_allowed(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("BASE_URL", "")
        assert is_valid is True
        assert msg == ""

    def test_url_optional_valid(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("BASE_URL", "http://bind.example.com")
        assert is_valid is True
        assert msg == ""

    def test_url_optional_invalid(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("BASE_URL", "not-a-url")
        assert is_valid is False
        assert "must be a valid HTTP/HTTPS URL or empty" in msg

    def test_proxy_empty_allowed(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("BIND_PROXY", "")
        assert is_valid is True
        assert msg == ""

    def test_proxy_socks5(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("BIND_PROXY", "socks5://user:pass@proxy:1080")
        assert is_valid is True
        assert msg == ""

    def test_proxy_http(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("BIND_PROXY", "http://proxy:8080")
        assert is_valid is True
        assert msg == ""

    def test_proxy_invalid_scheme(self):
        cm = ConfigManager()
        is_valid, msg = cm._validate("BIND_PROXY", "ftp://proxy:21")
        assert is_valid is False
        assert "valid proxy URL" in msg


class TestRestartDaemon:
    @patch("subprocess.run")
    def test_file_not_found_returns_false(self, mock_run, tmp_path):
        mock_run.side_effect = FileNotFoundError()
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        success, msg = cm.restart_daemon()
        assert success is False
        assert "systemctl not found. Running in development mode?" in msg

    @patch("subprocess.run")
    def test_timeout_returns_false(self, mock_run, tmp_path):
        def side_effect(*args, **kwargs):
            if args[0] == ["systemctl", "daemon-reload"]:
                return MagicMock()
            raise subprocess.TimeoutExpired("cmd", 30)

        mock_run.side_effect = side_effect
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        success, msg = cm.restart_daemon()
        assert success is False
        assert "Daemon restart timed out." in msg

    @patch("subprocess.run")
    def test_called_process_error_returns_false(self, mock_run, tmp_path):
        def side_effect(*args, **kwargs):
            if args[0] == ["systemctl", "daemon-reload"]:
                return MagicMock()
            raise subprocess.CalledProcessError(1, "cmd", stderr=b"unit error")

        mock_run.side_effect = side_effect
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        success, msg = cm.restart_daemon()
        assert success is False
        assert "unit error" in msg

    @patch("subprocess.run")
    def test_success_returns_true(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock()
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        success, msg = cm.restart_daemon()
        assert success is True
        assert "Daemon restarted successfully." in msg


class TestWriteConfigPreservesUnknownKeys:
    def test_non_defaults_key_is_preserved_after_write(self, tmp_path):
        """FLASK_SECRET_KEY and other admin keys must survive a UI save."""
        config_file = tmp_path / "config.env"
        config_file.write_text(
            "SCRAPE_INTERVAL=30\nFLASK_SECRET_KEY=supersecret\nPORT=5050\n",
            encoding="utf-8",
        )
        cm = ConfigManager(config_path=str(config_file))
        success, _ = cm.write_config({"SCRAPE_INTERVAL": "45"})
        assert success is True
        content = config_file.read_text()
        assert "FLASK_SECRET_KEY=supersecret" in content
        assert "PORT=5050" in content

    def test_non_defaults_key_appears_after_defaults_block(self, tmp_path):
        """Admin keys must be written after the DEFAULTS block, not mixed in."""
        config_file = tmp_path / "config.env"
        config_file.write_text("FLASK_SECRET_KEY=abc123\n", encoding="utf-8")
        cm = ConfigManager(config_path=str(config_file))
        cm.write_config({})
        content = config_file.read_text()
        # Admin block marker must be present
        assert "Admin-managed" in content
        # FLASK_SECRET_KEY must appear after the last DEFAULTS key
        last_default_pos = max(content.find(f"{k}=") for k in ConfigManager.DEFAULTS)
        assert content.find("FLASK_SECRET_KEY=abc123") > last_default_pos

    def test_write_with_no_existing_file_does_not_crash(self, tmp_path):
        """write_config() must not crash when config.env does not exist yet."""
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        success, _ = cm.write_config({})
        assert success is True


class TestNewValidators:
    def test_bind_job_timeout_valid(self):
        cm = ConfigManager()
        assert cm._validate("BIND_JOB_TIMEOUT", "3600") == (True, "")

    def test_bind_job_timeout_below_min(self):
        cm = ConfigManager()
        ok, msg = cm._validate("BIND_JOB_TIMEOUT", "30")
        assert ok is False
        assert "60" in msg

    def test_bind_job_timeout_above_max(self):
        cm = ConfigManager()
        ok, msg = cm._validate("BIND_JOB_TIMEOUT", "999999")
        assert ok is False

    def test_bind_ip_filter_true(self):
        cm = ConfigManager()
        assert cm._validate("BIND_IP_FILTER", "true") == (True, "")

    def test_bind_ip_filter_false(self):
        cm = ConfigManager()
        assert cm._validate("BIND_IP_FILTER", "false") == (True, "")

    def test_bind_ip_filter_invalid(self):
        cm = ConfigManager()
        ok, msg = cm._validate("BIND_IP_FILTER", "yes")
        assert ok is False
        assert "'true' or 'false'" in msg

    def test_bind_auth_enabled_invalid(self):
        cm = ConfigManager()
        ok, msg = cm._validate("BIND_AUTH_ENABLED", "1")
        assert ok is False

    def test_bind_proxies_empty_valid(self):
        cm = ConfigManager()
        assert cm._validate("BIND_PROXIES", "") == (True, "")

    def test_bind_proxies_single_valid(self):
        cm = ConfigManager()
        assert cm._validate("BIND_PROXIES", "socks5://host:1080") == (True, "")

    def test_bind_proxies_comma_separated_valid(self):
        cm = ConfigManager()
        ok, _ = cm._validate("BIND_PROXIES", "socks5://h1:1080, http://h2:8080")
        assert ok is True

    def test_bind_proxies_invalid_scheme(self):
        cm = ConfigManager()
        ok, msg = cm._validate("BIND_PROXIES", "ftp://host:21")
        assert ok is False
        assert "ftp://host:21" in msg


class TestCidrListValidator:
    """SEC-3: cidr_list validator (modeled on proxy_list) for trusted-proxy CIDRs."""

    def _cm(self):
        cm = ConfigManager()
        # Register the validator against a throwaway key on the instance so the
        # validator logic is exercised without coupling to DEFAULTS placement.
        cm.VALIDATORS = {**cm.VALIDATORS, "TEST_CIDRS": "cidr_list"}
        return cm

    def test_empty_valid(self):
        assert self._cm()._validate("TEST_CIDRS", "") == (True, "")

    def test_single_ipv4_cidr_valid(self):
        assert self._cm()._validate("TEST_CIDRS", "127.0.0.1/32") == (True, "")

    def test_single_ipv6_cidr_valid(self):
        assert self._cm()._validate("TEST_CIDRS", "::1/128") == (True, "")

    def test_bare_ip_valid(self):
        # ip_network with strict=False accepts a bare host address.
        assert self._cm()._validate("TEST_CIDRS", "10.0.0.5") == (True, "")

    def test_comma_separated_valid(self):
        ok, _ = self._cm()._validate("TEST_CIDRS", "127.0.0.1/32, ::1/128, 172.18.0.0/16")
        assert ok is True

    def test_invalid_entry_rejected(self):
        ok, msg = self._cm()._validate("TEST_CIDRS", "127.0.0.1/32, not-a-cidr")
        assert ok is False
        assert "not-a-cidr" in msg

    def test_invalid_prefix_rejected(self):
        ok, msg = self._cm()._validate("TEST_CIDRS", "192.168.0.0/99")
        assert ok is False


class TestConfigManagerInitPaths:
    def test_uses_opt_bind_path_when_it_exists(self, monkeypatch):
        monkeypatch.setattr(
            "src.config_manager.os.path.exists",
            lambda p: p == "/opt/bind/config.env",
        )
        cm = ConfigManager()
        assert cm.config_path == "/opt/bind/config.env"

    def test_uses_local_fallback_when_no_env_and_no_opt(self, monkeypatch):
        monkeypatch.setattr("src.config_manager.os.path.exists", lambda p: False)
        monkeypatch.delenv("BIND_DB_PATH", raising=False)
        cm = ConfigManager()
        assert cm.config_path.endswith("config.env")


class TestReadConfigEdgeCases:
    def test_skips_lines_without_equals(self, tmp_path):
        config_file = tmp_path / "config.env"
        config_file.write_text("INVALID_NO_EQUALS\nSCRAPE_INTERVAL=30\n")
        cm = ConfigManager(config_path=str(config_file))
        config = cm.read_config()
        assert config["SCRAPE_INTERVAL"] == "30"

    def test_oserror_returns_defaults(self, tmp_path, monkeypatch):
        config_file = tmp_path / "config.env"
        config_file.write_text("SCRAPE_INTERVAL=30\n")
        cm = ConfigManager(config_path=str(config_file))

        real_open = open

        def bad_open(path, *args, **kwargs):
            if str(config_file) == str(path):
                raise OSError("permission denied")
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", bad_open)
        config = cm.read_config()
        assert config.keys() == ConfigManager.DEFAULTS.keys()
        assert config["SCRAPE_INTERVAL"] == ConfigManager.DEFAULTS["SCRAPE_INTERVAL"]


class TestWriteConfigEdgeCases:
    def test_non_validated_key_is_written_without_error(self, tmp_path):
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        ok, _ = cm.write_config({"BIND_DB_PATH": "custom/bind.db"})
        assert ok is True

    def test_preserved_keys_skips_blank_lines_and_non_equals(self, tmp_path):
        config_file = tmp_path / "config.env"
        config_file.write_text("ADMIN_KEY=secret\n\n# a comment\nINVALID_LINE\n")
        cm = ConfigManager(config_path=str(config_file))
        ok, _ = cm.write_config({"SCRAPING_ENABLED": "true"})
        assert ok is True
        content = config_file.read_text()
        assert "ADMIN_KEY=secret" in content

    def test_oserror_reading_preserved_keys_preserves_existing_file(self, tmp_path, monkeypatch):
        config_file = tmp_path / "config.env"
        config_file.write_text("ADMIN_KEY=value\n")
        cm = ConfigManager(config_path=str(config_file))

        real_open = open

        def bad_open(path, *args, **kwargs):
            if str(config_file) == str(path) and "w" not in args:
                raise OSError("locked")
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", bad_open)
        ok, _ = cm.write_config({"SCRAPING_ENABLED": "true"})
        assert ok is False


class TestValidateEdgeCases:
    def test_validate_returns_true_for_key_without_validator(self, tmp_path):
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        is_valid, err = cm._validate("BIND_DB_PATH", "any/path.db")
        assert is_valid is True
        assert err == ""

    def test_validate_returns_true_for_unknown_validator_type(self, tmp_path):
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        cm.VALIDATORS = {"CUSTOM_KEY": "unknown_type"}
        is_valid, err = cm._validate("CUSTOM_KEY", "value")
        assert is_valid is True
        assert err == ""


class TestAtomicWrite:
    """ARCH-4: write_config must use os.replace (atomic), not open(..., 'w')."""

    def test_uses_os_replace_not_truncating_open(self):
        """Verify no open(config_path, 'w') call exists — atomicity is via os.replace."""
        import inspect

        from src.config_manager import ConfigManager

        source = inspect.getsource(ConfigManager.write_config)
        # The atomic pattern writes to a tmp file and replaces — never truncates config_path directly.
        # We confirm the source has os.replace and does NOT have open(..., "w") on config_path.
        assert "os.replace" in source
        # There must be no bare open with "w" mode directly to config_path
        assert 'open(self.config_path, "w"' not in source

    def test_no_tmp_file_left_on_success(self, tmp_path):
        """After a successful write, no .config_tmp_* file is left behind."""
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))
        ok, _ = cm.write_config({"SCRAPE_INTERVAL": "30"})
        assert ok is True
        leftovers = list(tmp_path.glob(".config_tmp_*"))
        assert leftovers == []

    def test_no_tmp_file_left_on_failure(self, tmp_path, monkeypatch):
        """On write failure, no .config_tmp_* file is left behind."""
        cm = ConfigManager(config_path=str(tmp_path / "config.env"))

        def bad_replace(src, dst):
            raise OSError("disk full")

        # Patch os.replace to simulate a failure after the tmp file is written.
        monkeypatch.setattr("src.config_manager.os.replace", bad_replace)
        ok, msg = cm.write_config({"SCRAPE_INTERVAL": "30"})
        assert ok is False
        leftovers = list(tmp_path.glob(".config_tmp_*"))
        assert leftovers == []


class TestBindDbPathPreservation:
    """ARCH-4(b): api_settings_post must not clobber BIND_DB_PATH."""

    def test_custom_bind_db_path_survives_write(self, tmp_path):
        """write_config called with a dict containing BIND_DB_PATH=/custom/bind.db
        must preserve that value after a round-trip through read_config."""
        config_file = tmp_path / "config.env"
        cm = ConfigManager(config_path=str(config_file))
        # Write initial config with custom DB path
        initial = cm.DEFAULTS.copy()
        initial["BIND_DB_PATH"] = "/custom/bind.db"
        ok, _ = cm.write_config(initial)
        assert ok is True

        # Now simulate what api_settings_post does: read → overlay UI keys → write
        merged = cm.read_config()
        # Overlay only the UI keys (do NOT include BIND_DB_PATH in the overlay)
        ui_overlay = {"SCRAPE_INTERVAL": "45", "ABB_URL": "http://example.com"}
        merged.update(ui_overlay)
        ok2, _ = cm.write_config(merged)
        assert ok2 is True

        final = cm.read_config()
        assert final["BIND_DB_PATH"] == "/custom/bind.db", (
            "BIND_DB_PATH must survive a settings POST that does not include it"
        )
        assert final["SCRAPE_INTERVAL"] == "45"


def test_rejects_nonliteral_config_values_before_replacement(tmp_path):
    dest = tmp_path / "config.env"
    manager = ConfigManager(str(dest))
    assert manager.write_config({})[0]
    baseline = dest.read_bytes()
    for suffix in ("\nextra", "\rextra", "\0", "\\"):
        assert not manager.write_config({"ABB_URL": "https://example.org/" + suffix})[0]
        assert dest.read_bytes() == baseline
