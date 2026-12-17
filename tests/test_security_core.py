"""
Pure-utility branch tests for src/security.py.

All tests here avoid Flask request context. The autouse `isolated_credentials`
fixture redirects CREDENTIALS_FILE to a temp path so no real credentials.json
is touched.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def isolated_credentials(tmp_path, monkeypatch):
    cred_path = str(tmp_path / "credentials.json")
    monkeypatch.setattr("src.security.CREDENTIALS_FILE", cred_path)
    return cred_path


# ---------------------------------------------------------------------------
# 2. _rotate_log_if_needed() — rotation branch
# ---------------------------------------------------------------------------


def test_rotate_log_trims_to_last_n_lines(tmp_path):
    from src.security import _rotate_log_if_needed

    log_file = tmp_path / "security.log"
    lines = [f"entry_{i}\n" for i in range(10)]
    log_file.write_text("".join(lines))

    _rotate_log_if_needed(str(log_file), max_lines=3)

    result = log_file.read_text().splitlines()
    assert len(result) == 3
    assert result[0] == "entry_7"
    assert result[-1] == "entry_9"


# ---------------------------------------------------------------------------
# 3. _migrate_credentials() — v1 → v2 migration body
# ---------------------------------------------------------------------------


def test_migrate_credentials_v1_to_v2(isolated_credentials):
    from src.security import _migrate_credentials

    v1 = {
        "version": 1,
        "username": "admin",
        "password_hash": "pbkdf2:sha256:abc",
        "created_at": "2024-01-01T00:00:00Z",
    }
    result = _migrate_credentials(v1)

    assert result["version"] == 4
    assert "failed_attempts" in result
    assert "locked_until" in result
    assert "last_login" in result
    assert "last_login_ip" in result
    assert result["failed_by_ip"] == {}


# ---------------------------------------------------------------------------
# 4. _save_credentials_raw() — OSError returns False
# ---------------------------------------------------------------------------


def test_save_credentials_raw_returns_false_on_oserror(isolated_credentials):
    from src.security import _save_credentials_raw

    with patch("src.security.os.replace", side_effect=OSError("permission denied")):
        assert _save_credentials_raw({"version": 2}) is False


# ---------------------------------------------------------------------------
# 5. is_account_locked() — lockout expired branch
# ---------------------------------------------------------------------------


def test_is_account_locked_clears_expired_lockout(tmp_path, monkeypatch):
    import src.security as _sec

    creds_file = tmp_path / "creds.json"
    past_time = datetime.now(timezone.utc) - timedelta(hours=2)
    creds = {
        "version": 2,
        "username": "admin",
        "password_hash": "x",
        "failed_attempts": 5,
        "locked_until": past_time.isoformat(timespec="microseconds").replace("+00:00", "Z"),
    }
    creds_file.write_text(json.dumps(creds))
    monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))

    is_locked, remaining = _sec.is_account_locked()

    assert is_locked is False
    assert remaining is None
    saved = json.loads(creds_file.read_text())
    assert saved["locked_until"] is None


# ---------------------------------------------------------------------------
# 6. is_account_locked() — ValueError / TypeError branch
# ---------------------------------------------------------------------------


def test_is_account_locked_returns_false_on_bad_timestamp(tmp_path, monkeypatch):
    import src.security as _sec

    creds_file = tmp_path / "creds.json"
    creds = {
        "version": 2,
        "username": "admin",
        "password_hash": "x",
        "failed_attempts": 0,
        "locked_until": "not-a-date",
    }
    creds_file.write_text(json.dumps(creds))
    monkeypatch.setattr(_sec, "CREDENTIALS_FILE", str(creds_file))

    is_locked, remaining = _sec.is_account_locked()

    assert is_locked is False
    assert remaining is None


# ---------------------------------------------------------------------------
# 7. get_allowed_networks() — env var branch
# ---------------------------------------------------------------------------


def test_get_allowed_networks_uses_env_var(monkeypatch):
    from src.security import get_allowed_networks

    monkeypatch.setenv("BIND_ALLOWED_IPS", "10.1.2.0/24,172.31.0.0/16")
    assert get_allowed_networks() == ["10.1.2.0/24", "172.31.0.0/16"]


# ---------------------------------------------------------------------------
# 8. is_ip_allowed() — invalid network in allowlist skipped
# ---------------------------------------------------------------------------


def test_is_ip_allowed_skips_invalid_cidr_entry(monkeypatch):
    from src.security import is_ip_allowed

    monkeypatch.setattr(
        "src.security.get_allowed_networks",
        lambda: ["not-valid-cidr", "10.0.0.0/8"],
    )
    assert is_ip_allowed("10.0.0.1") is True


# ---------------------------------------------------------------------------
# 9. get_client_ip() — invalid remote_addr returns fallback
# ---------------------------------------------------------------------------


def test_get_client_ip_returns_fallback_on_invalid_remote_addr():
    from src.security import get_client_ip

    req = MagicMock()
    req.remote_addr = "not-an-ip"
    assert get_client_ip(req) == "0.0.0.0"


@pytest.mark.parametrize("record", [None, [], {"version": "2"}, {"version": True}, {"version": 4}])
def test_invalid_record_fails_closed_without_rewriting(isolated_credentials, record):
    import src.security as security

    content = json.dumps(record)
    path = Path(isolated_credentials)
    path.write_text(content)
    assert security.is_setup_complete()
    assert security.load_credentials() == {}
    assert not security.check_password("admin", "Secure1!Staple", "127.0.0.1").ok
    security.record_failed_login("127.0.0.1")
    assert path.read_text() == content


def test_audit_log_limits_fields_and_records_one_line(tmp_path, monkeypatch, caplog):
    import src.security as security

    path = tmp_path / "audit.log"
    monkeypatch.setattr(security, "get_security_log_path", lambda: str(path))
    with caplog.at_level("INFO", logger="BIND.security"):
        security.log_security_event(
            "TEST", "name", "client", "first\r\nsecond\u2028third\x1b" + "x" * 2000
        )
    lines = path.read_text().splitlines()
    assert lines == [caplog.records[-1].getMessage()]
    assert len(lines[0]) < 600
    assert "first??second?third?" in lines[0]


def test_blocked_ip_cache_is_bounded(monkeypatch):
    import src.security as security

    cache = {}
    monkeypatch.setattr(security, "_IP_BLOCKED_LAST_LOG", cache)
    monkeypatch.setattr(security, "_IP_BLOCKED_CACHE_LIMIT", 2)
    assert security._should_log_blocked_ip("first")
    assert not security._should_log_blocked_ip("first")
    assert security._should_log_blocked_ip("second")
    assert security._should_log_blocked_ip("x" * 500)
    assert list(cache) == [("IP_BLOCKED", "second"), ("IP_BLOCKED", "x" * 128)]


def test_logs_dir_honours_bind_log_dir(monkeypatch, tmp_path):
    from src.security import get_logs_dir, get_security_log_path

    target = tmp_path / "data" / "logs"
    monkeypatch.setenv("BIND_LOG_DIR", str(target))
    assert get_logs_dir() == str(target)
    assert target.is_dir()
    assert get_security_log_path() == str(target / "security.log")


def test_empty_bind_log_dir_falls_back_to_default(monkeypatch):
    from src.security import get_base_dir, get_logs_dir

    monkeypatch.setenv("BIND_LOG_DIR", "")
    assert get_logs_dir() == os.path.join(get_base_dir(), "logs")


def test_import_creates_a_missing_data_folder(tmp_path):
    """A fresh checkout has no data folder; importing must create it, not fail."""
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "src"
    shutil.copytree(
        source, tmp_path / "src", ignore=shutil.ignore_patterns("static", "__pycache__")
    )
    result = subprocess.run(
        [sys.executable, "-c", "import src.security"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "BIND_LOG_DIR": str(tmp_path / "logs")},
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "data").is_dir()
