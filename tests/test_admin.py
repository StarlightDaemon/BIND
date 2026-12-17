"""The admin command (python -m src.admin): reset-password, disable-2fa, sign-out-all, unlock."""

import json
import os
import subprocess
import sys
from datetime import timedelta

import pytest
from src import admin, security

PASSWORD = "Secure1!Staple"
NEW_PASSWORD = "another-long-passphrase"


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "security.log"
    path.parent.mkdir()
    monkeypatch.setattr(security, "get_security_log_path", lambda: str(path))
    return path


@pytest.fixture
def no_account(tmp_path, monkeypatch, log_file):
    path = tmp_path / "credentials.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
    return path


@pytest.fixture
def account(no_account, log_file):
    assert security.save_credentials("admin", PASSWORD)[0]
    log_file.write_text("")
    return no_account


def _record(path):
    return json.loads(path.read_text())


def _write(path, record):
    path.write_text(json.dumps(record))


def _busy_record(path):
    """An account with sessions, remembered browsers, lockouts and two-step sign-in on."""
    record = _record(path)
    now = security._now_iso()
    # A lockout that is still running (it ends within the 15-minute limit).
    until = (security._now() + timedelta(minutes=10)).isoformat().replace("+00:00", "Z")
    lock = {"count": 5, "locked_until": until, "last_failed_at": now}
    record.update(
        failed_attempts=25,
        locked_until=until,
        last_failed_at=now,
        failed_by_ip={"192.168.1.9": dict(lock)},
        sessions={"sid-1": {"created_at": now, "last_seen_at": now, "device": "a" * 16}},
        trusted_devices={
            "a" * 16: {"secret_hash": "0" * 64, "created_at": now, "last_used_at": now}
        },
        failed_by_device={"a" * 16: dict(lock)},
        totp={"enabled": True, "secret": "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "backup_codes": []},
    )
    _write(path, record)
    return record


def _run(capsys, *argv):
    status = admin.main(list(argv))
    out, err = capsys.readouterr()
    return status, out, err


COMMANDS = [["reset-password", "--generate"], ["disable-2fa"], ["sign-out-all"], ["unlock"]]


@pytest.mark.parametrize("argv", COMMANDS)
def test_no_account_fails_clearly(no_account, log_file, capsys, argv):
    status, out, err = _run(capsys, *argv)
    assert status == 1 and out == ""
    assert "No administrator account exists yet" in err
    assert not no_account.exists()
    assert not log_file.exists()


@pytest.mark.parametrize("argv", COMMANDS)
def test_unreadable_file_fails_clearly(no_account, capsys, argv):
    no_account.write_text("{not json")
    status, _, err = _run(capsys, *argv)
    assert status == 1 and "cannot be read" in err
    assert no_account.read_text() == "{not json"


@pytest.mark.parametrize("argv", COMMANDS[1:])
def test_write_failure_fails_clearly(account, monkeypatch, capsys, argv):
    _busy_record(account)
    monkeypatch.setattr(security, "_locked_update", lambda mutator: False)
    status, _, err = _run(capsys, *argv)
    assert status == 1 and "could not be saved" in err


def test_no_command_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exc:
        admin.main([])
    assert exc.value.code == 2


class TestResetPassword:
    def test_generate(self, account, log_file, capsys):
        before = _busy_record(account)
        status, out, err = _run(capsys, "reset-password", "--generate")
        assert status == 0 and err == ""
        line, sentence = out.splitlines()
        assert line.startswith("New password for admin: ")
        password = line.rsplit(" ", 1)[1]
        assert len(password) == admin.GENERATED_LENGTH and password.isalnum()
        assert "not shown again" in sentence
        record = _record(account)
        assert security.check_password("admin", password, "10.0.0.1").ok
        assert not security.check_password("admin", PASSWORD, "10.0.0.2").ok
        # Everything that could keep someone else in or the owner out is gone.
        assert record["session_epoch"] != before["session_epoch"]
        assert record["sessions"] == {} and record["trusted_devices"] == {}
        assert record["failed_by_device"] == {} and record["failed_by_ip"] == {}
        assert record["failed_attempts"] == 0 and record["locked_until"] is None
        # Two-step sign-in is left as it is.
        assert record["totp"] == before["totp"]
        log = log_file.read_text()
        assert " ADMIN_RESET_PASSWORD admin local" in log
        assert password not in log

    def test_generated_passwords_differ_and_meet_the_rules(self):
        made = {admin.generate_password("admin") for _ in range(20)}
        assert len(made) == 20
        assert all(security.validate_password(p, "admin")[0] for p in made)

    def test_generate_retries_until_the_rules_pass(self, monkeypatch):
        answers = iter([(False, "no"), (True, "")])
        monkeypatch.setattr(security, "validate_password", lambda p, u: next(answers))
        assert len(admin.generate_password("admin")) == admin.GENERATED_LENGTH

    def test_prompted_twice(self, account, log_file, monkeypatch, capsys):
        prompts = []

        def fake_getpass(prompt):
            prompts.append(prompt)
            return NEW_PASSWORD

        monkeypatch.setattr(admin.getpass, "getpass", fake_getpass)
        status, out, _ = _run(capsys, "reset-password")
        assert status == 0 and len(prompts) == 2
        assert NEW_PASSWORD not in out and "was changed" in out
        assert security.check_password("admin", NEW_PASSWORD, "10.0.0.1").ok
        assert NEW_PASSWORD not in log_file.read_text()

    @pytest.mark.parametrize(
        ("answers", "message"),
        [
            ([NEW_PASSWORD, NEW_PASSWORD + "x"], "do not match"),
            (["short", "short"], "at least 12 characters"),
            (["password1234", "password1234"], "commonly used"),
            (["admin-is-my-name", "admin-is-my-name"], "user name"),
        ],
    )
    def test_refused(self, account, monkeypatch, capsys, answers, message):
        before = account.read_text()
        replies = iter(answers)
        monkeypatch.setattr(admin.getpass, "getpass", lambda prompt: next(replies))
        status, out, err = _run(capsys, "reset-password")
        assert status == 1 and out == "" and message in err
        assert account.read_text() == before

    @pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
    def test_no_terminal(self, account, monkeypatch, capsys, error):
        def fail(prompt):
            raise error

        monkeypatch.setattr(admin.getpass, "getpass", fail)
        status, _, err = _run(capsys, "reset-password")
        assert status == 1 and "--generate" in err

    def test_busy(self, account, monkeypatch, capsys):
        def busy(password):
            raise security.HashingBusy

        monkeypatch.setattr(security, "hash_password", busy)
        status, out, err = _run(capsys, "reset-password", "--generate")
        assert status == 1 and out == "" and security.BUSY_MESSAGE in err


class TestOtherCommands:
    def test_disable_2fa(self, account, log_file, capsys):
        _busy_record(account)
        status, out, _ = _run(capsys, "disable-2fa")
        assert status == 0 and "Two-step sign-in is off" in out
        record = _record(account)
        assert record["totp"] == {"enabled": False}
        assert record["sessions"]  # nobody is signed out by this
        assert " ADMIN_DISABLE_2FA admin local" in log_file.read_text()

    def test_disable_2fa_when_off(self, account, log_file, capsys):
        before = account.read_text()
        status, out, _ = _run(capsys, "disable-2fa")
        assert status == 0 and "already off" in out
        assert account.read_text() == before
        assert log_file.read_text() == ""

    def test_sign_out_all(self, account, log_file, capsys):
        before = _busy_record(account)
        status, out, _ = _run(capsys, "sign-out-all")
        assert status == 0 and "signed out" in out
        record = _record(account)
        assert record["sessions"] == {} and record["trusted_devices"] == {}
        assert record["session_epoch"] != before["session_epoch"]
        assert record["password_hash"] == before["password_hash"]
        assert record["totp"] == before["totp"]
        assert " ADMIN_SIGN_OUT_ALL admin local" in log_file.read_text()

    def test_unlock(self, account, log_file, capsys):
        before = _busy_record(account)
        assert security.is_account_locked(ip="192.168.1.9")[0]
        status, out, _ = _run(capsys, "unlock")
        assert status == 0 and "lockouts were cleared" in out
        record = _record(account)
        assert record["failed_attempts"] == 0 and record["locked_until"] is None
        assert record["failed_by_ip"] == {} and record["failed_by_device"] == {}
        # Sessions, devices and the password are not touched.
        assert record["sessions"] == before["sessions"]
        assert record["trusted_devices"] == before["trusted_devices"]
        assert record["password_hash"] == before["password_hash"]
        assert not security.is_account_locked(ip="192.168.1.9")[0]
        assert " ADMIN_UNLOCK admin local" in log_file.read_text()


class TestOwnershipAsRoot:
    """docker exec runs as root; files the command writes keep the app user's owner."""

    def test_every_written_file_keeps_the_owner(self, account, log_file, monkeypatch, capsys):
        log_file.unlink()  # the command creates the security log
        lock = account.parent / "credentials.json.lock"
        lock.unlink(missing_ok=True)
        st = os.stat(account)
        owner = (st.st_uid + 1, st.st_gid + 1)
        changed: list[str] = []
        monkeypatch.setattr(security.os, "geteuid", lambda: 0)
        monkeypatch.setattr(security, "_owner_for", lambda path: owner)

        def fake_fchown(fd, uid, gid):
            assert (uid, gid) == owner
            changed.append(os.readlink(f"/proc/self/fd/{fd}"))

        monkeypatch.setattr(security.os, "fchown", fake_fchown)
        assert _run(capsys, "unlock")[0] == 0
        names = {os.path.basename(p) for p in changed}
        assert str(log_file.name) in names
        assert "credentials.json.lock" in names
        # The new credentials file is written to a temporary name, then renamed.
        assert any(n.startswith("tmp") for n in names)

    def test_owner_for_uses_existing_file_or_folder(self, account, log_file, monkeypatch):
        monkeypatch.setattr(security.os, "geteuid", lambda: 0)
        st = os.stat(account)
        assert security._owner_for(str(account)) == (st.st_uid, st.st_gid)
        dst = os.stat(log_file.parent)
        assert security._owner_for(str(log_file)) == (dst.st_uid, dst.st_gid)

    def test_log_line_written_even_if_owner_cannot_change(self, account, log_file, monkeypatch):
        log_file.unlink()
        monkeypatch.setattr(security, "_owner_for", lambda path: (1, 1))

        def refuse(fd, uid, gid):
            raise PermissionError

        monkeypatch.setattr(security.os, "fchown", refuse)
        security.log_security_event("ADMIN_UNLOCK", "admin", "local")
        assert "ADMIN_UNLOCK" in log_file.read_text()

    def test_new_folder_gets_parent_owner(self, tmp_path, monkeypatch):
        st = os.stat(tmp_path)
        monkeypatch.setattr(security.os, "geteuid", lambda: 0)
        calls = []
        real_stat = os.stat

        def fake_stat(path, *args, **kwargs):
            result = real_stat(path, *args, **kwargs)
            if str(path).endswith("new-logs"):
                return os.stat_result((result.st_mode, 0, 0, 0, 0, 0, 0, 0, 0, 0))
            return result

        monkeypatch.setattr(security.os, "stat", fake_stat)
        monkeypatch.setattr(security.os, "chown", lambda p, u, g: calls.append((p, u, g)))
        monkeypatch.setenv("BIND_LOG_DIR", str(tmp_path / "new-logs"))
        assert security.get_logs_dir() == str(tmp_path / "new-logs")
        assert calls == [(str(tmp_path / "new-logs"), st.st_uid, st.st_gid)]
        calls.clear()
        security.get_logs_dir()  # exists now: left alone
        assert calls == []


def test_runs_as_a_module():
    result = subprocess.run(
        [sys.executable, "-m", "src.admin", "--help"],
        capture_output=True,
        text=True,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        check=False,
    )
    assert result.returncode == 0
    for command in ("reset-password", "disable-2fa", "sign-out-all", "unlock"):
        assert command in result.stdout


class TestPersistentAttack:
    """After unlock or reset-password the owner gets 15 minutes despite a running attack."""

    OWNER_IP = "192.168.1.10"

    @pytest.fixture
    def clock(self, monkeypatch):
        from datetime import datetime, timedelta, timezone

        state = {"now": datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)}
        monkeypatch.setattr(security, "_now", lambda: state["now"])

        def advance(**kwargs):
            state["now"] += timedelta(**kwargs)

        return advance

    @staticmethod
    def _attack(first, count=5):
        for i in range(first, first + count):
            for _ in range(security.MAX_FAILED_ATTEMPTS):
                security.check_password("admin", "nope-nope-nope", f"203.0.113.{i}")

    def test_reset_password_lets_the_owner_in(self, account, clock, capsys):
        status, out, _ = _run(capsys, "reset-password", "--generate")
        assert status == 0
        assert "You have 15 minutes to sign in" in out
        password = out.split(": ", 1)[1].split("\n", 1)[0]
        self._attack(0)
        result = security.check_password("admin", password, self.OWNER_IP)
        assert result.ok and not result.locked
        assert _record(account)["locked_until"] is None

    def test_unlock_survives_a_running_attack(self, account, clock, capsys):
        self._attack(0)
        assert security.check_password("admin", PASSWORD, self.OWNER_IP).locked
        status, out, _ = _run(capsys, "unlock")
        assert status == 0 and "You have 15 minutes to sign in" in out
        self._attack(5)
        assert security.check_password("admin", PASSWORD, self.OWNER_IP).ok
        # The per-address limit still holds for the attacker.
        assert security.check_password("admin", "nope-nope-nope", "203.0.113.5").locked

    def test_ceiling_returns_after_15_minutes(self, account, clock):
        assert security.admin_unlock()
        clock(minutes=15, seconds=1)
        self._attack(0)
        assert security.check_password("admin", PASSWORD, self.OWNER_IP).locked

    def test_far_future_suspension_counts_as_not_set(self, account, clock):
        record = _record(account)
        record["global_lock_suspended_until"] = "2999-01-01T00:00:00Z"
        _write(account, record)
        self._attack(0)
        assert security.check_password("admin", PASSWORD, self.OWNER_IP).locked

    @pytest.mark.parametrize("value", [5, 0, False, ["x"], {"a": 1}, True])
    def test_wrong_type_fails_closed(self, account, value):
        record = _record(account)
        record["global_lock_suspended_until"] = value
        _write(account, record)
        assert security.load_credentials() == {}
