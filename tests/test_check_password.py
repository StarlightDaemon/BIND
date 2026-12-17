"""The single password check (check_password) and the callers that use it."""

import json

import pytest
from src import security

PASSWORD = "Secure1!Staple"


@pytest.fixture
def events(monkeypatch):
    """Capture security log events instead of writing them."""
    seen: list[tuple] = []
    monkeypatch.setattr(security, "log_security_event", lambda *args: seen.append(args))
    monkeypatch.setattr("src.rss_server.log_security_event", lambda *args: seen.append(args))
    return seen


@pytest.fixture
def account(tmp_path, monkeypatch, events):
    path = tmp_path / "credentials.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
    assert security.save_credentials("admin", PASSWORD)[0]
    events.clear()
    return path


def _record(path):
    return json.loads(path.read_text())


class TestCheckPassword:
    def test_right_name_and_password(self, account):
        result = security.check_password("admin", PASSWORD, "10.0.0.1")
        assert result.ok
        assert result.username == "admin"
        assert result.binding == security.session_version(security.load_credentials())

    def test_success_records_nothing(self, account, events):
        before = account.read_text()
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert account.read_text() == before
        assert events == []

    def test_wrong_password_counts(self, account, events):
        result = security.check_password("admin", "WrongPass1!", "10.0.0.1")
        assert not result.ok and not result.locked
        assert _record(account)["failed_by_ip"]["10.0.0.1"]["count"] == 1
        assert events[0][0] == "LOGIN_FAILED"

    @pytest.mark.parametrize("name", ["Admin", "admin ", "adm", "", "ädmin", "admin\x00"])
    def test_wrong_name_counts_and_still_hashes(self, account, monkeypatch, name):
        checked = []
        original = security._hash_matches

        def spy(stored, password):
            checked.append(stored)
            return original(stored, password)

        monkeypatch.setattr(security, "_hash_matches", spy)
        result = security.check_password(name, PASSWORD, "10.0.0.1")
        assert not result.ok
        # The password was still checked, against the dummy hash.
        assert checked == [security._dummy_hash()]
        assert _record(account)["failed_attempts"] == 1

    def test_dummy_hash_is_made_like_a_real_one(self, account):
        real = _record(account)["password_hash"]
        dummy = security._dummy_hash()
        assert dummy.split("$")[:4] == real.split("$")[:4]
        assert security._dummy_hash() is dummy

    def test_no_account_checks_dummy_and_creates_nothing(self, tmp_path, monkeypatch, events):
        path = tmp_path / "none.json"
        monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
        checked = []
        monkeypatch.setattr(
            security, "_hash_matches", lambda stored, pw: checked.append(stored) or False
        )
        assert not security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert not security.check_password(None, PASSWORD, "10.0.0.1").ok
        assert checked == [security._dummy_hash()] * 2
        assert not path.exists()
        assert events == []

    def test_unreadable_file_fails_closed(self, account):
        account.write_text("{not json")
        assert not security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert account.read_text() == "{not json"

    def test_locked_client_gets_no_hash_work(self, account, monkeypatch):
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("10.0.0.1")

        def boom(*args):
            raise AssertionError("hashed while locked")

        monkeypatch.setattr(security, "_hash_matches", boom)
        result = security.check_password("admin", PASSWORD, "10.0.0.1")
        assert result.locked and not result.ok
        assert result.minutes and result.minutes > 0

    def test_attempt_that_locks_reports_locked(self, account):
        for _ in range(security.MAX_FAILED_ATTEMPTS - 1):
            assert not security.check_password("admin", "WrongPass1!", "10.0.0.1").locked
        result = security.check_password("admin", "WrongPass1!", "10.0.0.1")
        assert result.locked and result.minutes == security.LOCKOUT_DURATION_MINUTES

    def test_too_long_password_is_wrong_without_hashing_it(self, account, monkeypatch):
        long_password = "p" * (security.PASSWORD_CHECK_MAX_LENGTH + 1)
        record = _record(account)
        record["password_hash"] = security.hash_password(long_password)
        account.write_text(json.dumps(record))
        seen = []
        original = security._hash_matches
        monkeypatch.setattr(
            security,
            "_hash_matches",
            lambda stored, pw: seen.append(len(pw)) or original(stored, pw),
        )
        assert not security.check_password("admin", long_password, "10.0.0.1").ok
        assert seen == [0]

    def test_longest_checked_password_still_works(self, account):
        password = "p" * security.PASSWORD_CHECK_MAX_LENGTH
        record = _record(account)
        record["password_hash"] = security.hash_password(password)
        account.write_text(json.dumps(record))
        assert security.check_password("admin", password, "10.0.0.1").ok

    @pytest.mark.parametrize("stored", ["x", "pbkdf2:sha256:abc", "", None])
    def test_unusable_stored_hash_never_matches(self, stored):
        assert security._hash_matches(stored, PASSWORD) is False

    def test_unreadable_stored_hash_counts_as_wrong(self, account):
        record = _record(account)
        record["password_hash"] = "x"
        account.write_text(json.dumps(record))
        assert not security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert _record(account)["failed_attempts"] == 1

    def test_reauth_uses_account_name(self, account):
        result = security.check_password(None, PASSWORD, "10.0.0.1", purpose="settings")
        assert result.ok and result.username == "admin"

    def test_failed_reauth_is_logged_with_purpose(self, account, events):
        security.check_password(None, "WrongPass1!", "10.0.0.1", purpose="settings")
        assert events[0][0] == "REAUTH_FAILED"
        assert "purpose=settings" in events[0][3]
        assert "attempt=1" in events[0][3]
        assert _record(account)["failed_by_ip"]["10.0.0.1"]["count"] == 1

    def test_password_never_logged(self, account, events):
        security.check_password("admin", "WrongPass1!", "10.0.0.1")
        security.check_password(None, "WrongPass2!", "10.0.0.1", purpose="settings")
        assert "WrongPass" not in repr(events)


class TestClearFailures:
    def test_clears_counts_but_not_last_login(self, account):
        security.record_failed_login("10.0.0.1")
        security.record_failed_login("10.0.0.2")
        security.clear_failures("10.0.0.1")
        record = _record(account)
        assert record["failed_attempts"] == 0
        assert "10.0.0.1" not in record["failed_by_ip"]
        assert record["failed_by_ip"]["10.0.0.2"]["count"] == 1
        assert record["last_login"] is None

    def test_successful_login_stamps_last_login(self, account, events):
        security.record_successful_login("10.0.0.1")
        assert _record(account)["last_login_ip"] == "10.0.0.1"
        assert events[-1][0] == "LOGIN_SUCCESS"


class TestVerifyCredentials:
    def test_goes_through_check_password(self, account, monkeypatch):
        calls = []
        original = security.check_password
        monkeypatch.setattr(
            security,
            "check_password",
            lambda *a, **kw: calls.append(a) or original(*a, **kw),
        )
        assert security.verify_credentials("admin", PASSWORD, "10.0.0.1")
        assert calls == [("admin", PASSWORD, "10.0.0.1")]
        assert _record(account)["last_login_ip"] == "10.0.0.1"


class TestChangePasswordLockout:
    def test_wrong_current_password_counts(self, account, events):
        ok, message, status = security.change_password(
            "WrongPass1!", "NewSecure2@Staple", "10.0.0.1"
        )
        assert (ok, status) == (False, 400)
        assert "incorrect" in message
        assert _record(account)["failed_by_ip"]["10.0.0.1"]["count"] == 1
        assert events[0][0] == "REAUTH_FAILED"
        assert "purpose=password_change" in events[0][3]

    def test_locked_client_gets_429(self, account):
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("10.0.0.1")
        ok, message, status = security.change_password(PASSWORD, "NewSecure2@Staple", "10.0.0.1")
        assert (ok, status) == (False, 429)
        assert message.startswith("Too many failed sign-in attempts.")
        assert security.check_password("admin", PASSWORD, "10.0.0.2").ok

    def test_busy_is_503_and_counts_nothing(self, account, monkeypatch):
        monkeypatch.setattr(
            security, "check_password", lambda *a, **kw: security.AuthResult(ok=False, busy=True)
        )
        ok, message, status = security.change_password(PASSWORD, "NewSecure2@Staple", "10.0.0.1")
        assert (ok, message, status) == (False, security.BUSY_MESSAGE, 503)
        assert _record(account)["failed_attempts"] == 0

    def test_weak_new_password_uses_no_attempt(self, account):
        ok, _, status = security.change_password("WrongPass1!", "weak", "10.0.0.1")
        assert (ok, status) == (False, 400)
        assert _record(account)["failed_attempts"] == 0

    def test_success_clears_failures_keeps_last_login(self, account, events):
        security.record_failed_login("10.0.0.1")
        ok, _, status = security.change_password(PASSWORD, "NewSecure2@Staple", "10.0.0.1")
        assert (ok, status) == (True, 200)
        record = _record(account)
        assert record["failed_attempts"] == 0
        assert record["last_login"] is None
        assert events[-1][:2] == ("PASSWORD_CHANGED", "admin")
        assert security.check_password("admin", "NewSecure2@Staple", "10.0.0.1").ok

    def test_record_changed_meanwhile_is_not_overwritten(self, account, monkeypatch):
        original = security.clear_failures

        def change_elsewhere(ip, device_id=None):
            original(ip, device_id)
            record = _record(account)
            # What a password change elsewhere does: new hash, new epoch.
            record["password_hash"] = security.hash_password("OtherPass3#")
            record["session_epoch"] = "changed-elsewhere"
            account.write_text(json.dumps(record))

        monkeypatch.setattr(security, "clear_failures", change_elsewhere)
        ok, message, _ = security.change_password(PASSWORD, "NewSecure2@Staple", "10.0.0.1")
        assert not ok
        assert security.check_password("admin", "OtherPass3#", "10.0.0.1").ok


class TestRoutes:
    @pytest.fixture
    def web(self, client, account, monkeypatch, set_live_flag):
        monkeypatch.setattr("src.rss_server.is_setup_complete", security.is_setup_complete)
        set_live_flag("BIND_AUTH_ENABLED", "true")
        return client

    @staticmethod
    def _post(browser, path, payload):
        csrf = browser.get("/api/csrf-token").get_json()["csrf_token"]
        return browser.post(path, json=payload, headers={"X-CSRF-Token": csrf})

    def test_login_locked_is_429(self, web):
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("127.0.0.1")
        resp = self._post(web, "/api/login", {"username": "admin", "password": PASSWORD})
        assert resp.status_code == 429
        assert resp.get_json()["error"].startswith("Too many failed sign-in attempts.")

    def test_fifth_wrong_login_is_429(self, web):
        codes = [
            self._post(web, "/api/login", {"username": "nobody", "password": "x"}).status_code
            for _ in range(security.MAX_FAILED_ATTEMPTS)
        ]
        assert codes == [401] * (security.MAX_FAILED_ATTEMPTS - 1) + [429]

    def test_login_with_right_password(self, web, events):
        resp = self._post(web, "/api/login", {"username": "admin", "password": PASSWORD})
        assert resp.status_code == 200
        assert web.get("/api/settings").status_code == 200
        assert ("LOGIN_SUCCESS", "admin", "127.0.0.1") in events

    def test_password_change_locked_is_429(self, web):
        assert (
            self._post(web, "/api/login", {"username": "admin", "password": PASSWORD}).status_code
            == 200
        )
        web.delete_cookie("bind_device")  # the address's bucket applies
        for _ in range(security.MAX_FAILED_ATTEMPTS):
            security.record_failed_login("127.0.0.1")
        resp = self._post(
            web,
            "/api/settings/password",
            {
                "current_password": PASSWORD,
                "new_password": "NewSecure2@Staple",
                "confirm_new_password": "NewSecure2@Staple",
            },
        )
        assert resp.status_code == 429
        assert resp.get_json()["message"].startswith("Too many failed sign-in attempts.")

    def test_busy_answer(self, web, monkeypatch):
        monkeypatch.setattr(
            "src.rss_server.check_password",
            lambda *a, **kw: security.AuthResult(ok=False, busy=True),
        )
        resp = self._post(web, "/api/login", {"username": "admin", "password": PASSWORD})
        assert resp.status_code == 503
        assert resp.get_json()["error"] == security.BUSY_MESSAGE
