"""Argon2id hashing, credentials version 4, session binding and file ownership."""

import json
import os
import threading

import pytest
from src import security
from werkzeug.security import generate_password_hash

PASSWORD = "Secure1!Staple"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(security, "log_security_event", lambda *args: None)
    monkeypatch.setattr("src.rss_server.log_security_event", lambda *args: None)


@pytest.fixture
def path(tmp_path, monkeypatch):
    target = tmp_path / "credentials.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(target))
    return target


@pytest.fixture
def account(path):
    assert security.save_credentials("admin", PASSWORD)[0]
    return path


def _record(path):
    return json.loads(path.read_text())


def _v3_record(password_hash, **extra):
    record = {
        "version": 3,
        "username": "admin",
        "password_hash": password_hash,
        "created_at": "2024-01-01T00:00:00Z",
        "updated_at": "2024-01-01T00:00:00Z",
        "failed_attempts": 0,
        "locked_until": None,
        "failed_by_ip": {},
        "last_login": None,
        "last_login_ip": None,
    }
    record.update(extra)
    return record


class TestHashing:
    def test_production_parameters(self, real_password_hashing):
        assert (security.ARGON2_TIME_COST, security.ARGON2_MEMORY_COST) == (1, 47104)
        assert security.ARGON2_PARALLELISM == 1
        hashed = security.hash_password(PASSWORD)
        assert hashed.startswith("$argon2id$v=19$m=47104,t=1,p=1$")
        with security._hash_slot():
            assert security._hash_matches(hashed, PASSWORD)
            assert not security._hash_matches(hashed, "WrongPass1!")
        assert not security._needs_rehash(hashed)

    def test_new_account_is_argon2id(self, account):
        assert _record(account)["password_hash"].startswith("$argon2id$")

    @pytest.mark.parametrize("method", ["scrypt", "pbkdf2:sha256:1000"])
    def test_older_hash_still_signs_in_and_is_replaced(self, path, method):
        path.write_text(json.dumps(_v3_record(generate_password_hash(PASSWORD, method=method))))
        result = security.check_password("admin", PASSWORD, "10.0.0.1")
        assert result.ok
        stored = _record(path)["password_hash"]
        assert stored.startswith("$argon2id$")
        # The binding did not change: the session started from this check
        # stays valid after the hash was replaced.
        assert result.binding == security.session_version(_record(path))
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok

    def test_wrong_password_does_not_replace_older_hash(self, path):
        legacy = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
        path.write_text(json.dumps(_v3_record(legacy)))
        assert not security.check_password("admin", "WrongPass1!", "10.0.0.1").ok
        assert _record(path)["password_hash"] == legacy

    def test_argon2id_with_other_parameters_is_replaced(self, account):
        from argon2 import PasswordHasher

        weaker = PasswordHasher(time_cost=1, memory_cost=16, parallelism=1).hash(PASSWORD)
        record = _record(account)
        record["password_hash"] = weaker
        account.write_text(json.dumps(record))
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert _record(account)["password_hash"] != weaker

    def test_argon2i_is_replaced(self, account):
        from argon2 import PasswordHasher, Type

        other = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1, type=Type.I).hash(
            PASSWORD
        )
        record = _record(account)
        record["password_hash"] = other
        account.write_text(json.dumps(record))
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert _record(account)["password_hash"].startswith("$argon2id$")

    def test_rehash_skipped_when_hash_changed_meanwhile(self, path, monkeypatch):
        legacy = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
        path.write_text(json.dumps(_v3_record(legacy)))
        security.load_credentials()  # migrate first
        hasher = security._PASSWORD_HASHER

        class Racing:
            def hash(self, password):
                record = _record(path)
                record["password_hash"] = "changed-meanwhile"
                path.write_text(json.dumps(record))
                return hasher.hash(password)

            def __getattr__(self, name):
                return getattr(hasher, name)

        monkeypatch.setattr(security, "_PASSWORD_HASHER", Racing())
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert _record(path)["password_hash"] == "changed-meanwhile"

    def test_broken_argon2_hash_never_matches(self):
        with security._hash_slot():
            assert not security._hash_matches("$argon2id$v=19$garbage", PASSWORD)
        assert security._needs_rehash("$argon2id$v=19$garbage")

    def test_dummy_follows_the_stored_hash_kind(self, path):
        legacy = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
        assert security._dummy_hash(legacy).startswith("pbkdf2:sha256:1000$")
        assert security._dummy_hash(None).startswith("$argon2id$")
        assert security._dummy_hash("nonsense:method$x$y").startswith("$argon2id$")
        assert security._dummy_hash(legacy) is security._dummy_hash(legacy)

    def test_dummy_cache_stays_small(self):
        for rounds in range(1, 7):
            security._dummy_hash(f"pbkdf2:sha256:{rounds}$a$b")
        assert len(security._dummy_hashes) <= 4


class TestBusy:
    @pytest.fixture
    def full(self, monkeypatch):
        slots = threading.BoundedSemaphore(1)
        slots.acquire()
        monkeypatch.setattr(security, "_HASH_SLOTS", slots)
        monkeypatch.setattr(security, "HASH_WAIT_SECONDS", 0.01)
        yield
        slots.release()

    def test_check_is_busy_and_counts_nothing(self, account, full):
        result = security.check_password("admin", "WrongPass1!", "10.0.0.1")
        assert result.busy and not result.ok and not result.locked
        assert _record(account)["failed_attempts"] == 0

    def test_hash_password_raises(self, full):
        with pytest.raises(security.HashingBusy):
            security.hash_password(PASSWORD)

    def test_setup_says_busy(self, path, full):
        assert security.save_credentials("admin", PASSWORD) == (False, security.BUSY_MESSAGE)
        assert not path.exists()

    def test_change_password_busy_while_hashing_new(self, account, monkeypatch):
        def busy(password):
            raise security.HashingBusy

        monkeypatch.setattr(security, "hash_password", busy)
        assert security.change_password(PASSWORD, "NewSecure2@Staple") == (
            False,
            security.BUSY_MESSAGE,
            503,
        )
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok

    def test_login_route_says_busy(self, client, account, full, set_live_flag):
        set_live_flag("BIND_AUTH_ENABLED", "true")
        csrf = client.get("/api/csrf-token").get_json()["csrf_token"]
        resp = client.post(
            "/api/login",
            json={"username": "admin", "password": PASSWORD},
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 503
        assert resp.get_json()["error"] == "Busy, try again in a moment."

    def test_two_checks_can_run_at_once(self):
        assert security.HASH_CONCURRENCY == 2
        assert security.HASH_WAIT_SECONDS == 5.0


class TestVersion4:
    def test_new_account_fields(self, account):
        record = _record(account)
        assert record["version"] == 4
        assert len(record["session_salt"]) == 64
        int(record["session_salt"], 16)
        assert record["session_epoch"]
        assert record["sessions"] == {}
        assert record["trusted_devices"] == {}
        assert record["failed_by_device"] == {}
        assert record["totp"] == {"enabled": False}
        assert not os.path.exists(str(account) + ".pre-v4")

    def test_migration_from_3(self, path):
        original = json.dumps(
            _v3_record(
                generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000"),
                session_epoch="kept-epoch",
                failed_by_ip={"10.0.0.9": {"count": 2, "locked_until": None}},
            )
        )
        path.write_text(original)
        creds = security.load_credentials()
        assert creds["version"] == 4
        record = _record(path)
        assert record["session_epoch"] == "kept-epoch"
        assert len(record["session_salt"]) == 64
        assert record["failed_by_ip"]["10.0.0.9"]["count"] == 2
        for key in ("sessions", "trusted_devices", "failed_by_device"):
            assert record[key] == {}
        assert record["totp"] == {"enabled": False}
        copy = path.parent / "credentials.json.pre-v4"
        assert copy.read_text() == original
        assert copy.stat().st_mode & 0o777 == 0o600
        # The salt is made once: later reads and writes keep it.
        salt = record["session_salt"]
        security.record_failed_login("10.0.0.1")
        assert _record(path)["session_salt"] == salt

    def test_copy_is_never_overwritten(self, path):
        first = json.dumps(
            _v3_record(generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000"))
        )
        path.write_text(first)
        security.load_credentials()
        path.write_text(json.dumps(_v3_record("pbkdf2:sha256:1000$x$y", username="second")))
        security.load_credentials()
        assert (path.parent / "credentials.json.pre-v4").read_text() == first

    def test_migration_from_1(self, path):
        raw = json.dumps({"username": "admin", "password_hash": "x"})
        path.write_text(raw)
        assert security.load_credentials()["version"] == 4
        assert (path.parent / "credentials.json.pre-v4").read_text() == raw

    def test_copy_failure_keeps_old_file_and_fails_closed(self, path, monkeypatch):
        original = json.dumps(_v3_record("pbkdf2:sha256:1000$x$y"))
        path.write_text(original)

        def fail(raw):
            raise OSError("disk full")

        monkeypatch.setattr(security, "_write_pre_v4_copy", fail)
        assert security.load_credentials() == {}
        assert path.read_text() == original
        assert not security.check_password("admin", PASSWORD, "10.0.0.1").ok

    def test_copy_write_error_cleans_up(self, path, monkeypatch):
        path.write_text(json.dumps(_v3_record("pbkdf2:sha256:1000$x$y")))

        def broken_fsync(fd):
            raise OSError("io error")

        monkeypatch.setattr(security.os, "fsync", broken_fsync)
        with pytest.raises(OSError):
            security._write_pre_v4_copy(b"{}")
        assert sorted(p.name for p in path.parent.iterdir()) == ["credentials.json"]

    @pytest.mark.parametrize(
        "change",
        [
            {"version": 5},
            {"session_salt": ""},
            {"session_epoch": ""},
            {"session_salt": 7},
            {"sessions": []},
            {"sessions": {"a": "b"}},
            {"trusted_devices": {"a": 1}},
            {"failed_by_device": {"a": {"count": "1"}}},
            {"totp": {"enabled": "yes"}},
            {"totp": []},
        ],
    )
    def test_malformed_version_4_fails_closed(self, account, change):
        record = _record(account)
        record.update(change)
        account.write_text(json.dumps(record))
        assert security.load_credentials() == {}
        assert not security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert _record(account) == record

    def test_missing_v4_field_fails_closed(self, account):
        record = _record(account)
        del record["session_salt"]
        account.write_text(json.dumps(record))
        assert security.load_credentials() == {}

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
    def test_unreadable_file_fails_closed(self, account):
        account.chmod(0)
        try:
            assert security.load_credentials() == {}
            assert not security.check_password("admin", PASSWORD, "10.0.0.1").ok
            assert security.change_password(PASSWORD, "NewSecure2@Staple")[0] is False
        finally:
            account.chmod(0o600)


class TestSessionsAndEpoch:
    def test_password_change_rotates_epoch_keeps_salt(self, account):
        before = _record(account)
        assert security.change_password(PASSWORD, "NewSecure2@Staple")[0]
        after = _record(account)
        assert after["session_salt"] == before["session_salt"]
        assert after["session_epoch"] != before["session_epoch"]
        assert security.session_version(after) != security.session_version(before)

    def test_rehash_keeps_browser_signed_in(self, client, path, set_live_flag, monkeypatch):
        monkeypatch.setattr("src.rss_server.is_setup_complete", security.is_setup_complete)
        set_live_flag("BIND_AUTH_ENABLED", "true")
        legacy = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
        path.write_text(json.dumps(_v3_record(legacy)))
        csrf = client.get("/api/csrf-token").get_json()["csrf_token"]
        resp = client.post(
            "/api/login",
            json={"username": "admin", "password": PASSWORD},
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 200
        assert _record(path)["password_hash"].startswith("$argon2id$")
        assert client.get("/api/settings").status_code == 200

    def test_old_style_cookie_does_not_work_after_upgrade(self, client, path, set_live_flag):
        import hashlib

        set_live_flag("BIND_AUTH_ENABLED", "true")
        legacy = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
        path.write_text(json.dumps(_v3_record(legacy, session_epoch="e1")))
        old_binding = hashlib.sha256(f"{legacy}\ne1".encode()).hexdigest()
        with client.session_transaction() as sess:
            sess["authenticated"] = True
            sess["credential_version"] = old_binding
        assert client.get("/api/settings").status_code == 401


class TestOwnership:
    def test_not_root_changes_nothing(self, account, monkeypatch):
        monkeypatch.setattr(security.os, "geteuid", lambda: 1000)
        assert security._owner_for(str(account)) is None

    def test_root_keeps_owner_of_file_or_folder(self, account, monkeypatch):
        monkeypatch.setattr(security.os, "geteuid", lambda: 0)
        st = account.stat()
        assert security._owner_for(str(account)) == (st.st_uid, st.st_gid)
        missing = account.parent / "new.json"
        dst = account.parent.stat()
        assert security._owner_for(str(missing)) == (dst.st_uid, dst.st_gid)
        assert security._owner_for("/no/such/dir/x.json") is None

    def test_root_writes_hand_files_to_owner(self, account, monkeypatch):
        st = account.stat()
        calls = []
        monkeypatch.setattr(security.os, "geteuid", lambda: 0)
        monkeypatch.setattr(security, "_owner_for", lambda p: (st.st_uid + 1, st.st_gid + 1))
        monkeypatch.setattr(security.os, "fchown", lambda fd, uid, gid: calls.append((uid, gid)))
        assert security.change_password(PASSWORD, "NewSecure2@Staple")[0]
        assert calls
        assert set(calls) == {(st.st_uid + 1, st.st_gid + 1)}

    def test_matching_owner_is_left_alone(self, account, monkeypatch):
        calls = []
        monkeypatch.setattr(security.os, "fchown", lambda *a: calls.append(a))
        st = account.stat()
        with open(account, "rb") as f:
            security._keep_owner(f.fileno(), (st.st_uid, st.st_gid))
            security._keep_owner(f.fileno(), None)
        assert calls == []
