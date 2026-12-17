import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from src.security import (
    MAX_FAILED_ATTEMPTS,
    _rotate_log_if_needed,
    get_client_ip,
    is_account_locked,
    is_ip_allowed,
    load_credentials,
    record_failed_login,
    save_credentials,
    validate_password,
    verify_credentials,
)


class TestValidatePassword:
    def test_too_short(self):
        is_valid, msg = validate_password("short1!")
        assert is_valid is False
        assert msg == "Use at least 12 characters."

    def test_no_number_or_symbol_needed(self):
        is_valid, msg = validate_password("only plain lowercase words")
        assert (is_valid, msg) == (True, "")

    def test_valid(self):
        is_valid, msg = validate_password("Secure1!Staple")
        assert is_valid is True
        assert msg == ""


class TestIsIpAllowed:
    def test_localhost_allowed(self):
        assert is_ip_allowed("127.0.0.1") is True

    def test_private_192_allowed(self):
        assert is_ip_allowed("192.168.1.50") is True

    def test_private_10_allowed(self):
        assert is_ip_allowed("10.0.0.1") is True

    def test_public_rejected(self):
        assert is_ip_allowed("8.8.8.8") is False

    def test_invalid_string_rejected(self):
        assert is_ip_allowed("not-an-ip") is False


class TestGetClientIp:
    def test_trusted_proxy_honours_xff(self):
        req = MagicMock()
        req.remote_addr = "127.0.0.1"
        req.headers.get = lambda k, default="": "203.0.113.1" if k == "X-Forwarded-For" else default
        assert get_client_ip(req) == "203.0.113.1"

    def test_untrusted_direct_ignores_xff(self):
        req = MagicMock()
        req.remote_addr = "203.0.113.5"
        req.headers.get = lambda k, default="": "10.0.0.1" if k == "X-Forwarded-For" else default
        assert get_client_ip(req) == "203.0.113.5"

    def test_none_request_returns_sentinel(self):
        assert get_client_ip(None) == "0.0.0.0"


class TestRotateLogIfNeeded:
    def test_under_limit_no_rotation(self, tmp_path):
        log_file = tmp_path / "security.log"
        lines = [f"line_{i}\n" for i in range(5)]
        log_file.write_text("".join(lines))
        _rotate_log_if_needed(str(log_file), max_lines=10)
        assert len(log_file.read_text().splitlines()) == 5

    def test_over_limit_trims_to_max(self, tmp_path):
        log_file = tmp_path / "security.log"
        lines = [f"line_{i}\n" for i in range(20)]
        log_file.write_text("".join(lines))
        _rotate_log_if_needed(str(log_file), max_lines=10)
        content = log_file.read_text().splitlines()
        assert len(content) == 10
        assert content[0] == "line_10"
        assert content[-1] == "line_19"


class TestCredentialLifecycle:
    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    @patch("src.security.log_security_event")
    def test_invalid_username_rejected(self, mock_log, mock_ip, monkeypatch, tmp_path):
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(tmp_path / "creds.json"))
        success, msg = save_credentials("ab", "Secure1!Staple")
        assert success is False
        assert "Username" in msg

    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    @patch("src.security.log_security_event")
    def test_weak_password_rejected(self, mock_log, mock_ip, monkeypatch, tmp_path):
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(tmp_path / "creds.json"))
        success, msg = save_credentials("admin", "weak")
        assert success is False

    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    @patch("src.security.log_security_event")
    def test_save_then_load(self, mock_log, mock_ip, monkeypatch, tmp_path):
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(tmp_path / "creds.json"))
        success, _ = save_credentials("admin", "Secure1!Staple")
        assert success is True
        creds = load_credentials()
        assert creds["username"] == "admin"
        assert "password_hash" in creds

    def test_load_missing_file_returns_empty(self, monkeypatch, tmp_path):
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(tmp_path / "does_not_exist.json"))
        assert load_credentials() == {}

    def test_load_corrupt_json_returns_empty(self, monkeypatch, tmp_path):
        creds_file = tmp_path / "creds.json"
        creds_file.write_text("not valid json")
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(creds_file))
        assert load_credentials() == {}


class TestAccountLockout:
    def setup_method(self):
        self.minimal_creds = {
            "version": 2,
            "username": "admin",
            "password_hash": "x",
            "failed_attempts": 0,
            "locked_until": None,
        }

    def test_not_locked_when_no_locked_until(self, monkeypatch, tmp_path):
        creds_file = tmp_path / "creds.json"
        creds_file.write_text(json.dumps(self.minimal_creds))
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(creds_file))
        is_locked, _ = is_account_locked()
        assert is_locked is False

    def test_locked_when_future_timestamp(self, monkeypatch, tmp_path):
        creds_file = tmp_path / "creds.json"
        future_time = datetime.now(timezone.utc) + timedelta(minutes=10)
        self.minimal_creds["locked_until"] = future_time.isoformat(timespec="microseconds").replace(
            "+00:00", "Z"
        )
        creds_file.write_text(json.dumps(self.minimal_creds))
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(creds_file))
        is_locked, minutes = is_account_locked()
        assert is_locked is True
        assert minutes > 0

    def test_expired_lock_is_cleared(self, monkeypatch, tmp_path):
        creds_file = tmp_path / "creds.json"
        past_time = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.minimal_creds["locked_until"] = past_time.isoformat(timespec="microseconds").replace(
            "+00:00", "Z"
        )
        creds_file.write_text(json.dumps(self.minimal_creds))
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(creds_file))
        is_locked, _ = is_account_locked()
        assert is_locked is False
        creds = json.loads(creds_file.read_text())
        assert creds["locked_until"] is None

    @patch("src.security.get_client_ip", return_value="1.2.3.4")
    @patch("src.security.log_security_event")
    def test_lockout_triggered_after_max_attempts(self, mock_log, mock_ip, monkeypatch, tmp_path):
        # v3 semantics: MAX_FAILED_ATTEMPTS from one IP locks *that IP*, not the
        # global account (which only trips at the GLOBAL ceiling).
        creds_file = tmp_path / "creds.json"
        creds_file.write_text(json.dumps(self.minimal_creds))
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(creds_file))
        for _ in range(MAX_FAILED_ATTEMPTS):
            record_failed_login("1.2.3.4")
        creds = json.loads(creds_file.read_text())
        # Global lockout NOT yet engaged (below the global ceiling).
        assert creds["locked_until"] is None
        # The offending IP is locked.
        assert creds["failed_by_ip"]["1.2.3.4"]["locked_until"] is not None
        assert is_account_locked(ip="1.2.3.4")[0] is True
        # A different IP is still allowed.
        assert is_account_locked(ip="9.9.9.9")[0] is False


class TestVerifyCredentials:
    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    @patch("src.security.log_security_event")
    def test_correct_credentials_returns_true(self, mock_log, mock_ip, monkeypatch, tmp_path):
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(tmp_path / "creds.json"))
        save_credentials("admin", "Secure1!Staple")
        assert verify_credentials("admin", "Secure1!Staple", ip="127.0.0.1") is True

    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    @patch("src.security.log_security_event")
    def test_wrong_password_returns_false(self, mock_log, mock_ip, monkeypatch, tmp_path):
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(tmp_path / "creds.json"))
        save_credentials("admin", "Secure1!Staple")
        assert verify_credentials("admin", "WrongPass1!", ip="127.0.0.1") is False

    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    @patch("src.security.log_security_event")
    def test_wrong_username_returns_false(self, mock_log, mock_ip, monkeypatch, tmp_path):
        monkeypatch.setattr("src.security.CREDENTIALS_FILE", str(tmp_path / "creds.json"))
        save_credentials("admin", "Secure1!Staple")
        assert verify_credentials("wronguser", "Secure1!Staple", ip="127.0.0.1") is False


# ---------------------------------------------------------------------------
# Additional coverage: edge-case branches in src/security.py
# ---------------------------------------------------------------------------
import pytest  # noqa: E402


class TestGetSecurityLogPath:
    def test_path_under_base_dir(self, monkeypatch, tmp_path):
        import src.security as _sec

        monkeypatch.setattr(_sec, "get_base_dir", lambda: str(tmp_path))
        assert _sec.get_security_log_path() == str(tmp_path / "logs" / "security.log")


class TestLogSecurityEvent:
    def test_writes_event_to_file(self, tmp_path, monkeypatch):
        import src.security as _sec

        log_file = tmp_path / "security.log"
        monkeypatch.setattr(_sec, "get_security_log_path", lambda: str(log_file))
        _sec.log_security_event("LOGIN_SUCCESS", "admin", "127.0.0.1")
        content = log_file.read_text()
        assert "LOGIN_SUCCESS" in content
        assert "admin" in content

    def test_details_appended_when_provided(self, tmp_path, monkeypatch):
        import src.security as _sec

        log_file = tmp_path / "security.log"
        monkeypatch.setattr(_sec, "get_security_log_path", lambda: str(log_file))
        _sec.log_security_event("LOGIN_FAILED", "admin", "1.2.3.4", "attempt=3")
        assert "attempt=3" in log_file.read_text()

    def test_oserror_on_write_silenced(self, monkeypatch):
        import src.security as _sec

        monkeypatch.setattr(_sec, "get_security_log_path", lambda: "/no/such/path/sec.log")
        _sec.log_security_event("LOGIN_SUCCESS", "admin", "127.0.0.1")  # must not raise


class TestRotateLogOsError:
    def test_nonexistent_path_silenced(self):
        _rotate_log_if_needed("/no/such/path/security.log", max_lines=10)  # must not raise


class TestCredentialMigration:
    def test_v1_creds_migrated_on_load(self, monkeypatch, tmp_path):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        v1 = {"username": "admin", "password_hash": "hash", "created_at": "2024-01-01T00:00:00Z"}
        creds_file.write_text(json.dumps(v1))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        result = _sec.load_credentials()
        assert result["version"] == 4
        assert "failed_attempts" in result
        assert "locked_until" in result
        assert "last_login" in result
        assert result["last_login_ip"] is None
        assert result["failed_by_ip"] == {}

    def test_migrate_preserves_username(self):
        import src.security as _sec

        v1 = {"username": "admin", "password_hash": "hash", "created_at": "2024-01-01T00:00:00Z"}
        with patch("src.security._save_credentials_raw", return_value=True):
            result = _sec._migrate_credentials(v1)
        assert result["username"] == "admin"
        assert result["version"] == 4


class TestSaveCredentialsRawOsError:
    def test_returns_false_when_directory_missing(self, monkeypatch, tmp_path):
        import src.security as _sec

        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(tmp_path / "missing_dir" / "creds.json"))
        assert _sec._save_credentials_raw({"version": 2}) is False


class TestSaveCredentialsSaveFails:
    def test_returns_failure_message(self, monkeypatch, tmp_path):
        import src.security as _sec

        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(tmp_path / "creds.json"))
        with patch("src.security._save_credentials_raw", return_value=False):
            success, msg = _sec.save_credentials("admin", "Secure1!Staple")
        assert success is False
        assert "Failed" in msg


class TestChangePassword:
    def _write_creds(self, creds_file, password="Secure1!Staple"):
        from werkzeug.security import generate_password_hash as _gph

        creds = {
            "version": 2,
            "username": "admin",
            "password_hash": _gph(password),
            "failed_attempts": 0,
            "locked_until": None,
            "last_login": None,
            "last_login_ip": None,
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-01T00:00:00Z",
        }
        creds_file.write_text(json.dumps(creds))

    @patch("src.security.log_security_event")
    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    def test_no_creds_returns_error(self, mock_ip, mock_log, monkeypatch, tmp_path):
        import src.security as _sec

        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(tmp_path / "none.json"))
        ok, msg, status = _sec.change_password("old", "NewSecure1!Staple")
        assert ok is False
        assert status == 400
        assert "No credentials" in msg

    @patch("src.security.log_security_event")
    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    def test_wrong_current_password_rejected(self, mock_ip, mock_log, monkeypatch, tmp_path):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        self._write_creds(creds_file)
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        ok, msg, status = _sec.change_password("WrongOld1!", "NewSecure1!Staple")
        assert ok is False
        assert status == 400
        assert "incorrect" in msg

    @patch("src.security.log_security_event")
    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    def test_weak_new_password_rejected(self, mock_ip, mock_log, monkeypatch, tmp_path):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        self._write_creds(creds_file)
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        ok, _, _ = _sec.change_password("Secure1!Staple", "weak")
        assert ok is False

    @patch("src.security.log_security_event")
    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    def test_save_fail_returns_error(self, mock_ip, mock_log, monkeypatch, tmp_path):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        self._write_creds(creds_file)
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        # Upgrade the record (and its hash) first; only the password save fails.
        assert _sec.check_password("admin", "Secure1!Staple", "127.0.0.1").ok
        with patch("src.security._save_credentials_raw", return_value=False):
            ok, msg, status = _sec.change_password("Secure1!Staple", "NewSecure1!Staple")
        assert ok is False
        assert status == 500
        assert "Failed" in msg


class TestIsAccountLockedParseError:
    def test_invalid_locked_until_returns_not_locked(self, monkeypatch, tmp_path):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        creds = {
            "version": 2,
            "username": "admin",
            "password_hash": "x",
            "failed_attempts": 0,
            "locked_until": "not-a-datetime",
        }
        creds_file.write_text(json.dumps(creds))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        is_locked, _ = _sec.is_account_locked()
        assert is_locked is False


class TestRecordFailedLoginNoCreds:
    def test_empty_creds_returns_silently(self, monkeypatch, tmp_path):
        import src.security as _sec

        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(tmp_path / "none.json"))
        _sec.record_failed_login("127.0.0.1")  # must not raise


class TestRecordSuccessfulLoginNoCreds:
    def test_empty_creds_returns_silently(self, monkeypatch, tmp_path):
        import src.security as _sec

        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(tmp_path / "none.json"))
        _sec.record_successful_login("127.0.0.1")  # must not raise


class TestVerifyCredentialsEdgeCases:
    def test_no_creds_returns_false(self, monkeypatch, tmp_path):
        import src.security as _sec

        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(tmp_path / "none.json"))
        assert _sec.verify_credentials("admin", "Secure1!Staple") is False

    @patch("src.security.log_security_event")
    def test_locked_account_returns_false(self, mock_log, monkeypatch, tmp_path):
        import src.security as _sec
        from werkzeug.security import generate_password_hash as _gph

        creds_file = tmp_path / "creds.json"
        future = (
            (datetime.now(timezone.utc) + timedelta(minutes=10))
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )
        creds = {
            "version": 2,
            "username": "admin",
            "password_hash": _gph("Secure1!Staple"),
            "failed_attempts": 5,
            "locked_until": future,
            "last_login": None,
            "last_login_ip": None,
        }
        creds_file.write_text(json.dumps(creds))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        assert _sec.verify_credentials("admin", "Secure1!Staple", ip="127.0.0.1") is False


class TestGetAllowedNetworksEnv:
    def test_env_var_overrides_defaults(self, monkeypatch):
        import src.security as _sec

        monkeypatch.setenv("BIND_ALLOWED_IPS", "192.168.1.0/24,10.0.0.0/8")
        assert _sec.get_allowed_networks() == ["192.168.1.0/24", "10.0.0.0/8"]


class TestIsIpAllowedInvalidNetwork:
    def test_invalid_network_in_list_is_skipped(self, monkeypatch):
        monkeypatch.setenv("BIND_ALLOWED_IPS", "not-a-cidr,192.168.1.0/24")
        assert is_ip_allowed("192.168.1.50") is True


class TestGetClientIpEdgeCases:
    def test_invalid_remote_addr_returns_sentinel(self):
        req = MagicMock()
        req.remote_addr = "not-an-ip"
        assert get_client_ip(req) == "0.0.0.0"

    def test_trusted_proxy_no_xff_returns_direct_ip(self):
        req = MagicMock()
        req.remote_addr = "127.0.0.1"
        req.headers.get = lambda k, default="": ""
        assert get_client_ip(req) == "127.0.0.1"


class TestIpAllowlistMiddleware:
    def _make_app(self, config=None):
        """config: optional LiveConfig injected into the middleware (Wave 5-B)."""
        import src.security as _sec
        from flask import Flask

        app = Flask(__name__)
        app.config["TESTING"] = True
        _sec.ip_allowlist_middleware(app, config)

        @app.route("/probe")
        def probe():
            return "ok"

        return app

    def test_filter_disabled_allows_any_ip(self, tmp_path):
        # BIND_IP_FILTER is read through LiveConfig now; env vars set after
        # import are ignored, so inject a config with the flag pinned off.
        from src.config_manager import LiveConfig

        cfg = LiveConfig(str(tmp_path / "config.env"), env={"BIND_IP_FILTER": "false"})
        resp = (
            self._make_app(cfg).test_client().get("/probe", environ_base={"REMOTE_ADDR": "8.8.8.8"})
        )
        assert resp.status_code == 200

    def test_filter_disabled_via_config_file_edit_applies_live(self, tmp_path):
        """SEC-2: flipping BIND_IP_FILTER in config.env applies to the NEXT
        request through the same middleware — no restart, no new instance."""
        from src.config_manager import LiveConfig

        config_file = tmp_path / "config.env"
        config_file.write_text("BIND_IP_FILTER=true\n")
        cfg = LiveConfig(str(config_file), env={})
        client = self._make_app(cfg).test_client()
        assert client.get("/probe", environ_base={"REMOTE_ADDR": "8.8.8.8"}).status_code == 403
        config_file.write_text("BIND_IP_FILTER=false\n")
        assert client.get("/probe", environ_base={"REMOTE_ADDR": "8.8.8.8"}).status_code == 200

    def test_blocked_ip_returns_403(self, monkeypatch, tmp_path):
        from src.config_manager import LiveConfig

        cfg = LiveConfig(str(tmp_path / "config.env"), env={"BIND_IP_FILTER": "true"})
        monkeypatch.setenv("BIND_ALLOWED_IPS", "192.168.1.0/24")
        resp = (
            self._make_app(cfg).test_client().get("/probe", environ_base={"REMOTE_ADDR": "8.8.8.8"})
        )
        assert resp.status_code == 403


class TestCheckAuth:
    def _write_creds(self, tmp_path, locked=False):
        from werkzeug.security import generate_password_hash as _gph

        locked_until = None
        if locked:
            locked_until = (
                (datetime.now(timezone.utc) + timedelta(minutes=10))
                .isoformat(timespec="microseconds")
                .replace("+00:00", "Z")
            )
        creds = {
            "version": 2,
            "username": "admin",
            "password_hash": _gph("Secure1!Staple"),
            "failed_attempts": 5 if locked else 0,
            "locked_until": locked_until,
            "last_login": None,
            "last_login_ip": None,
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-01T00:00:00Z",
        }
        creds_file = tmp_path / "creds.json"
        creds_file.write_text(json.dumps(creds))
        return creds_file

    @patch("src.security.log_security_event")
    def test_locked_account_returns_false(self, mock_log, monkeypatch, tmp_path):
        import src.security as _sec
        from flask import Flask

        creds_file = self._write_creds(tmp_path, locked=True)
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        app = Flask(__name__)
        with app.test_request_context("/"):
            assert _sec.check_auth("admin", "Secure1!Staple") is False

    @patch("src.security.log_security_event")
    def test_setup_complete_valid_creds_returns_true(self, mock_log, monkeypatch, tmp_path):
        import src.security as _sec
        from flask import Flask

        creds_file = self._write_creds(tmp_path)
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        app = Flask(__name__)
        with app.test_request_context("/"):
            assert _sec.check_auth("admin", "Secure1!Staple") is True


class TestRequiresAuth:
    @pytest.fixture
    def auth_client(self, tmp_path, monkeypatch):
        import src.security as _sec
        from flask import Flask
        from werkzeug.security import generate_password_hash as _gph

        # Flip the live flag on the module's LiveConfig snapshot — setenv after
        # import no longer affects it (Wave 5-B precedence).
        monkeypatch.setitem(_sec.live_config.env_snapshot, "BIND_AUTH_ENABLED", "true")
        creds_file = tmp_path / "creds.json"
        creds = {
            "version": 2,
            "username": "admin",
            "password_hash": _gph("Secure1!Staple"),
            "failed_attempts": 0,
            "locked_until": None,
            "last_login": None,
            "last_login_ip": None,
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-01T00:00:00Z",
        }
        creds_file.write_text(json.dumps(creds))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        monkeypatch.setattr(_sec, "log_security_event", lambda *a, **kw: None)

        app = Flask(__name__)
        app.config["TESTING"] = True

        @app.route("/protected")
        @_sec.requires_auth
        def protected():
            return "ok", 200

        return app.test_client()

    def test_no_auth_returns_401(self, auth_client):
        assert auth_client.get("/protected").status_code == 401

    def test_wrong_password_returns_401(self, auth_client):
        import base64

        token = base64.b64encode(b"admin:WrongPass1!").decode()
        resp = auth_client.get("/protected", headers={"Authorization": f"Basic {token}"})
        assert resp.status_code == 401

    def test_correct_credentials_returns_200(self, auth_client):
        import base64

        token = base64.b64encode(b"admin:Secure1!Staple").decode()
        resp = auth_client.get("/protected", headers={"Authorization": f"Basic {token}"})
        assert resp.status_code == 200

    def test_locked_account_returns_403(self, tmp_path, monkeypatch):
        import src.security as _sec
        from flask import Flask

        monkeypatch.setitem(_sec.live_config.env_snapshot, "BIND_AUTH_ENABLED", "true")
        creds_file = tmp_path / "locked.json"
        future = (
            (datetime.now(timezone.utc) + timedelta(minutes=10))
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )
        creds = {
            "version": 2,
            "username": "admin",
            "password_hash": "x",
            "failed_attempts": 5,
            "locked_until": future,
            "last_login": None,
            "last_login_ip": None,
        }
        creds_file.write_text(json.dumps(creds))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))

        app = Flask(__name__)
        app.config["TESTING"] = True

        @app.route("/protected")
        @_sec.requires_auth
        def protected():
            return "ok", 200

        assert app.test_client().get("/protected").status_code == 403


class TestRemainingBranches:
    """Five small tests for the last uncovered branches."""

    # 145->157: _migrate_credentials with version already >= 2 skips the if block
    def test_migrate_v2_to_v3_adds_failed_by_ip(self):
        import src.security as _sec

        v2 = {
            "version": 2,
            "username": "admin",
            "password_hash": "x",
            "failed_attempts": 0,
            "locked_until": None,
        }
        with patch("src.security._save_credentials_raw", return_value=True):
            result = _sec._migrate_credentials(v2.copy())
        assert result["version"] == 4
        assert result["username"] == "admin"
        assert result["failed_by_ip"] == {}

    def test_migrate_already_v3_returns_unchanged(self):
        import src.security as _sec

        v3 = {
            "version": 3,
            "username": "admin",
            "password_hash": "x",
            "failed_attempts": 0,
            "locked_until": None,
            "failed_by_ip": {"1.2.3.4": {"count": 2, "locked_until": None}},
        }
        result = _sec._migrate_credentials(v3.copy())
        assert result["version"] == 4
        assert result["username"] == "admin"
        # Idempotent: existing per-IP state untouched.
        assert result["failed_by_ip"]["1.2.3.4"]["count"] == 2

    # 270-273: change_password success path (log + return True)
    @patch("src.security.log_security_event")
    @patch("src.security.get_client_ip", return_value="127.0.0.1")
    def test_change_password_success(self, mock_ip, mock_log, monkeypatch, tmp_path):
        import src.security as _sec
        from werkzeug.security import generate_password_hash as _gph

        creds_file = tmp_path / "creds.json"
        creds = {
            "version": 2,
            "username": "admin",
            "password_hash": _gph("Secure1!Staple"),
            "failed_attempts": 0,
            "locked_until": None,
            "last_login": None,
            "last_login_ip": None,
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-01T00:00:00Z",
        }
        creds_file.write_text(json.dumps(creds))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        ok, msg, _ = _sec.change_password("Secure1!Staple", "NewSecure2@Staple")
        assert ok is True
        assert "changed" in msg.lower()

    # 478: check_ip_allowlist returns None when IP is allowed
    def test_allowlist_allowed_ip_passes(self, monkeypatch):
        import src.security as _sec
        from flask import Flask

        monkeypatch.setitem(_sec.live_config.env_snapshot, "BIND_IP_FILTER", "true")
        monkeypatch.setenv("BIND_ALLOWED_IPS", "127.0.0.1/32")
        app = Flask(__name__)
        app.config["TESTING"] = True
        _sec.ip_allowlist_middleware(app)

        @app.route("/probe")
        def probe():
            return "ok"

        resp = app.test_client().get("/probe", environ_base={"REMOTE_ADDR": "127.0.0.1"})
        assert resp.status_code == 200

    # 504: check_auth returns False when setup is not complete
    def test_check_auth_setup_not_complete_returns_false(self, monkeypatch, tmp_path):
        import src.security as _sec
        from flask import Flask

        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(tmp_path / "no_creds.json"))
        app = Flask(__name__)
        with app.test_request_context("/"):
            assert _sec.check_auth("admin", "Secure1!Staple") is False

    # 523: requires_auth skips auth when BIND_AUTH_ENABLED=false
    def test_requires_auth_disabled_passes_through(self, monkeypatch):
        import src.security as _sec
        from flask import Flask

        monkeypatch.setitem(_sec.live_config.env_snapshot, "BIND_AUTH_ENABLED", "false")
        app = Flask(__name__)
        app.config["TESTING"] = True

        @app.route("/open")
        @_sec.requires_auth
        def open_route():
            return "ok", 200

        resp = app.test_client().get("/open")
        assert resp.status_code == 200


def _mock_req(remote_addr, xff=None):
    """Build a mock request with a given peer and optional X-Forwarded-For."""
    req = MagicMock()
    req.remote_addr = remote_addr

    def _get(key, default=""):
        if key == "X-Forwarded-For":
            return xff if xff is not None else default
        return default

    req.headers.get = _get
    return req


class TestGetClientIpTopologies:
    """SEC-3: rightmost-untrusted XFF parsing against real ingress topologies."""

    def test_no_proxy_ignores_spoofed_xff(self):
        # Direct internet client, untrusted peer; spoofed XFF must be ignored.
        req = _mock_req("203.0.113.7", xff="192.168.1.1")
        assert get_client_ip(req) == "203.0.113.7"

    def test_loopback_nginx_honest_client(self):
        # nginx on loopback forwards a single honest client.
        req = _mock_req("127.0.0.1", xff="203.0.113.7")
        assert get_client_ip(req) == "203.0.113.7"

    def test_loopback_nginx_spoofing_client(self):
        # Attacker prepends a private IP; nginx appends the real client + peer.
        # Rightmost-untrusted must return the real client, not the spoof. <- the fix
        req = _mock_req("127.0.0.1", xff="192.168.1.10, 203.0.113.7")
        assert get_client_ip(req) == "203.0.113.7"

    def test_container_proxy(self, monkeypatch):
        # Proxy in another container: peer is RFC-1918, declared trusted. <- the fix
        monkeypatch.setenv("BIND_TRUSTED_PROXIES", "172.18.0.0/16")
        req = _mock_req("172.18.0.5", xff="203.0.113.7")
        assert get_client_ip(req) == "203.0.113.7"

    def test_container_proxy_with_spoof(self, monkeypatch):
        # Attacker prepends a private IP behind a container proxy.
        monkeypatch.setenv("BIND_TRUSTED_PROXIES", "172.18.0.0/16")
        req = _mock_req("172.18.0.5", xff="10.0.0.1, 203.0.113.7")
        assert get_client_ip(req) == "203.0.113.7"

    def test_chain_fully_trusted_returns_leftmost(self):
        # Whole chain is loopback: prefer leftmost XFF entry.
        req = _mock_req("127.0.0.1", xff="127.0.0.1")
        assert get_client_ip(req) == "127.0.0.1"

    def test_empty_xff_trusted_peer_returns_peer(self):
        req = _mock_req("127.0.0.1", xff="")
        assert get_client_ip(req) == "127.0.0.1"

    def test_malformed_xff_entry_returned_verbatim(self):
        # Documented choice: stop at the malformed token and return it verbatim.
        # The rightmost token here ("203.0.113.7") is parseable, so confirm a
        # malformed rightmost token is the one that surfaces.
        req = _mock_req("127.0.0.1", xff="203.0.113.7, garbage")
        assert get_client_ip(req) == "garbage"

    def test_malformed_entry_denied_by_is_ip_allowed(self):
        # Confirm the safety premise: unparseable input fails the allowlist.
        assert is_ip_allowed("garbage") is False

    def test_default_trusted_proxies_unset_matches_loopback(self, monkeypatch):
        # With BIND_TRUSTED_PROXIES unset, behaviour is byte-identical to the
        # historical loopback-only trust model for the honest-client case.
        monkeypatch.delenv("BIND_TRUSTED_PROXIES", raising=False)
        req = _mock_req("127.0.0.1", xff="203.0.113.7")
        assert get_client_ip(req) == "203.0.113.7"

    def test_spoofed_private_ip_denied_end_to_end(self, monkeypatch):
        # End-to-end: loopback peer + spoofed private XFF must NOT pass the
        # allowlist (the real client 203.0.113.7 is not allowed).
        import src.security as _sec
        from flask import Flask

        monkeypatch.setitem(_sec.live_config.env_snapshot, "BIND_IP_FILTER", "true")
        monkeypatch.setenv("BIND_ALLOWED_IPS", "192.168.1.0/24")
        monkeypatch.delenv("BIND_TRUSTED_PROXIES", raising=False)

        app = Flask(__name__)
        app.config["TESTING"] = True
        _sec.ip_allowlist_middleware(app)

        @app.route("/probe")
        def probe():
            return "ok"

        resp = app.test_client().get(
            "/probe",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"X-Forwarded-For": "192.168.1.10, 203.0.113.7"},
        )
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Wave 4-C — SEC-7: per-IP lockout (schema v3), global ceiling, migration,
# concurrent read-modify-write integrity.
# ---------------------------------------------------------------------------


class TestPerIpLockout:
    def _setup(self, tmp_path, monkeypatch):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        with patch("src.security.log_security_event"):
            _sec.save_credentials("admin", "Secure1!Staple")
        return _sec, creds_file

    def test_one_ip_locked_other_ip_allowed(self, tmp_path, monkeypatch):
        _sec, creds_file = self._setup(tmp_path, monkeypatch)
        with patch("src.security.log_security_event"):
            for _ in range(MAX_FAILED_ATTEMPTS):
                _sec.record_failed_login("1.1.1.1")
        # Offending IP is locked.
        assert _sec.is_account_locked(ip="1.1.1.1")[0] is True
        # A different IP is still allowed.
        assert _sec.is_account_locked(ip="2.2.2.2")[0] is False
        # Global account is NOT locked (below the global ceiling).
        assert _sec.is_account_locked()[0] is False

    def test_global_ceiling_locks_all_ips(self, tmp_path, monkeypatch):
        from src.security import GLOBAL_MAX_FAILED_ATTEMPTS

        _sec, creds_file = self._setup(tmp_path, monkeypatch)
        with patch("src.security.log_security_event"):
            # Spread failures across distinct IPs so no single per-IP counter is
            # what trips the lock — only the global ceiling.
            for i in range(GLOBAL_MAX_FAILED_ATTEMPTS):
                _sec.record_failed_login(f"10.0.0.{i}")
        # Global lock engaged → even an unseen IP is locked.
        assert _sec.is_account_locked()[0] is True
        assert _sec.is_account_locked(ip="9.9.9.9")[0] is True

    def test_successful_login_clears_own_ip_and_global(self, tmp_path, monkeypatch):
        _sec, creds_file = self._setup(tmp_path, monkeypatch)
        with patch("src.security.log_security_event"):
            for _ in range(3):
                _sec.record_failed_login("1.1.1.1")
            _sec.record_successful_login("1.1.1.1")
        creds = json.loads(creds_file.read_text())
        assert creds["failed_attempts"] == 0
        assert creds["locked_until"] is None
        assert "1.1.1.1" not in creds["failed_by_ip"]

    def test_stale_zero_count_entries_pruned(self, tmp_path, monkeypatch):
        _sec, creds_file = self._setup(tmp_path, monkeypatch)
        # Inject a stale entry: expired lockout, zero count.
        creds = json.loads(creds_file.read_text())
        creds["failed_by_ip"]["8.8.8.8"] = {"count": 0, "locked_until": None}
        creds_file.write_text(json.dumps(creds))
        with patch("src.security.log_security_event"):
            _sec.record_failed_login("1.1.1.1")
        creds = json.loads(creds_file.read_text())
        assert "8.8.8.8" not in creds["failed_by_ip"]
        assert creds["failed_by_ip"]["1.1.1.1"]["count"] == 1

    @staticmethod
    def _expire_ip_lock(creds_file, ip):
        creds = json.loads(creds_file.read_text())
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        creds["failed_by_ip"][ip]["locked_until"] = past
        creds_file.write_text(json.dumps(creds))

    def test_expired_ip_lock_gives_fresh_attempts(self, tmp_path, monkeypatch):
        _sec, creds_file = self._setup(tmp_path, monkeypatch)
        with patch("src.security.log_security_event"):
            for _ in range(MAX_FAILED_ATTEMPTS):
                _sec.record_failed_login("1.1.1.1")
            self._expire_ip_lock(creds_file, "1.1.1.1")
            assert _sec.is_account_locked(ip="1.1.1.1")[0] is False
            # One mistyped password after the lockout ends must not re-lock.
            _sec.record_failed_login("1.1.1.1")
        assert _sec.is_account_locked(ip="1.1.1.1")[0] is False
        creds = json.loads(creds_file.read_text())
        entry = creds["failed_by_ip"]["1.1.1.1"]
        assert entry["count"] == 1
        assert entry["locked_until"] is None

    def test_expired_ip_lock_entries_pruned(self, tmp_path, monkeypatch):
        _sec, creds_file = self._setup(tmp_path, monkeypatch)
        with patch("src.security.log_security_event"):
            for _ in range(MAX_FAILED_ATTEMPTS):
                _sec.record_failed_login("1.1.1.1")
            self._expire_ip_lock(creds_file, "1.1.1.1")
            _sec.record_failed_login("2.2.2.2")
        creds = json.loads(creds_file.read_text())
        assert "1.1.1.1" not in creds["failed_by_ip"]
        assert creds["failed_by_ip"]["2.2.2.2"]["count"] == 1

    def test_expired_global_check_keeps_fresh_lock(self, tmp_path, monkeypatch):
        """A worker that saw an expired global lock must not erase a new one set meanwhile."""
        _sec, creds_file = self._setup(tmp_path, monkeypatch)
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        future = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
        stale = json.loads(creds_file.read_text())
        stale["locked_until"] = past
        stale["failed_attempts"] = 25
        fresh = dict(stale, locked_until=future, failed_attempts=26)
        creds_file.write_text(json.dumps(fresh))
        # The unlocked read returns the stale (expired) view; the locked
        # read-modify-write sees the fresh lock on disk.
        with (
            patch.object(_sec, "load_credentials", return_value=stale),
            patch("src.security.log_security_event") as mock_log,
        ):
            _sec.is_account_locked()
        creds = json.loads(creds_file.read_text())
        assert creds["locked_until"] == future
        assert creds["failed_attempts"] == 26
        assert not any(c.args and c.args[0] == "ACCOUNT_UNLOCKED" for c in mock_log.call_args_list)


class TestCredentialMigrationV3:
    def test_v2_active_lockout_migrates_to_v3_still_locked(self, tmp_path, monkeypatch):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        future = (
            (datetime.now(timezone.utc) + timedelta(minutes=10))
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )
        v2 = {
            "version": 2,
            "username": "admin",
            "password_hash": "x",
            "failed_attempts": 5,
            "locked_until": future,
            "last_login": None,
            "last_login_ip": None,
        }
        creds_file.write_text(json.dumps(v2))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))

        result = _sec.load_credentials()
        assert result["version"] == 4
        assert result["failed_by_ip"] == {}
        # The pre-existing global lockout is preserved untouched.
        assert result["locked_until"] == future
        assert result["failed_attempts"] == 5
        assert _sec.is_account_locked()[0] is True

    def test_migration_is_idempotent(self, tmp_path, monkeypatch):
        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        v3 = {
            "version": 3,
            "username": "admin",
            "password_hash": "x",
            "failed_attempts": 0,
            "locked_until": None,
            "failed_by_ip": {"7.7.7.7": {"count": 2, "locked_until": None}},
        }
        creds_file.write_text(json.dumps(v3))
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        result = _sec.load_credentials()
        assert result["version"] == 4
        assert result["failed_by_ip"]["7.7.7.7"]["count"] == 2


class TestConcurrentRecordFailedLogin:
    def test_interleaved_failed_logins_no_lost_update(self, tmp_path, monkeypatch):
        """Two interleaved record_failed_login calls via threads against a tmp_path
        credentials file → final count == 2 (no lost update under the full-cycle
        exclusive lock)."""
        import threading

        import src.security as _sec

        creds_file = tmp_path / "creds.json"
        monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))
        monkeypatch.setattr(_sec, "log_security_event", lambda *args: None)
        _sec.save_credentials("admin", "Secure1!Staple")

        barrier = threading.Barrier(2)

        def worker():
            barrier.wait()
            for _ in range(10):
                _sec.record_failed_login("3.3.3.3")

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        creds = json.loads(creds_file.read_text())
        # 20 total failed logins from one IP; the global counter must reflect all
        # of them with no dropped increments.
        assert creds["failed_attempts"] == 20
        assert creds["failed_by_ip"]["3.3.3.3"]["count"] == 20


def test_first_setup_creates_only_one_account(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    import src.security as security

    path = tmp_path / "account.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
    monkeypatch.setattr(security, "log_security_event", lambda *args: None)
    names = ["first_admin", "second_admin"]
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(
            workers.map(lambda name: security.save_credentials(name, "Secure1!Staple")[0], names)
        )
    assert results.count(True) == 1
    assert security.load_credentials()["username"] == names[results.index(True)]
    assert path.stat().st_mode & 0o777 == 0o600


def test_password_change_preserves_concurrent_login_bookkeeping(tmp_path, monkeypatch):
    import src.security as security

    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(tmp_path / "account.json"))
    monkeypatch.setattr(security, "log_security_event", lambda *args: None)
    assert security.save_credentials("admin", "Secure1!Staple")[0]
    generate = security.hash_password

    def generate_while_login_occurs(password):
        security.record_failed_login("127.0.0.1")
        return generate(password)

    monkeypatch.setattr(security, "hash_password", generate_while_login_occurs)
    assert security.change_password("Secure1!Staple", "NewSecure1!Staple")[0]
    assert security.load_credentials()["failed_attempts"] == 1
