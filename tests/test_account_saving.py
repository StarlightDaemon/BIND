"""Saving the account file: disks without hard links, full disks, crashes and the log."""

import errno
import json
import os
import threading

import pytest
from src import admin, security
from tests.test_credentials_v4 import PASSWORD, _record, _v3_record
from werkzeug.security import generate_password_hash


@pytest.fixture
def path(tmp_path, monkeypatch):
    target = tmp_path / "credentials.json"
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(target))
    monkeypatch.setattr(security, "get_security_log_path", lambda: str(tmp_path / "security.log"))
    monkeypatch.setattr(security, "_unsaved_logged", {}, raising=False)
    monkeypatch.setattr("src.rss_server.is_setup_complete", security.is_setup_complete)
    return target


@pytest.fixture(params=[errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EACCES])
def no_hard_links(request, monkeypatch):
    def refuse(source, target, **kwargs):
        raise OSError(request.param, os.strerror(request.param), source, None, target)

    monkeypatch.setattr(os, "link", refuse)


@pytest.fixture
def old_account(path):
    path.write_text(
        json.dumps(_v3_record(generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")))
    )
    return path


def leftovers(path):
    return [name for name in os.listdir(path.parent) if name.startswith("tmp")]


class TestWithoutHardLinks:
    def test_account_can_be_created(self, path, no_hard_links):
        assert security.save_credentials("admin", PASSWORD)[0]
        assert path.stat().st_mode & 0o777 == 0o600
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert leftovers(path) == []

    def test_an_existing_account_is_never_replaced(self, path, no_hard_links):
        assert security.save_credentials("first", PASSWORD)[0]
        before = path.read_bytes()
        assert not security.save_credentials("second", PASSWORD)[0]
        assert path.read_bytes() == before
        assert leftovers(path) == []

    def test_neither_is_a_damaged_or_dangling_one(self, path, no_hard_links):
        path.write_text("")
        assert not security.save_credentials("admin", PASSWORD)[0]
        assert path.read_text() == ""
        path.unlink()
        path.symlink_to(path.parent / "elsewhere.json")
        assert not security.save_credentials("admin", PASSWORD)[0]
        assert path.is_symlink()

    def test_only_one_of_many_at_once(self, path, no_hard_links):
        together = threading.Barrier(8)
        results = {}

        def create(name):
            together.wait()
            results[name] = security.save_credentials(name, PASSWORD)[0]

        threads = [threading.Thread(target=create, args=(f"owner_{n}",)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        winners = [name for name, saved in results.items() if saved]
        assert winners == [_record(path)["username"]]
        assert leftovers(path) == []

    def test_old_account_is_upgraded_and_its_copy_kept(self, old_account, no_hard_links):
        before = old_account.read_bytes()
        assert security.check_password("admin", PASSWORD, "10.0.0.1").ok
        assert _record(old_account)["version"] == 4
        copy = old_account.parent / "credentials.json.pre-v4"
        assert copy.read_bytes() == before
        assert copy.stat().st_mode & 0o777 == 0o600
        assert leftovers(old_account) == []

    def test_an_existing_copy_is_kept(self, old_account, no_hard_links, monkeypatch):
        copy = old_account.parent / "credentials.json.pre-v4"
        real = os.path.exists
        # Another process makes the copy just after this one looked for it.
        monkeypatch.setattr(os.path, "exists", lambda p: p != str(copy) and real(p))
        copy.write_text("first copy")
        assert security.load_credentials()["version"] == 4
        assert copy.read_text() == "first copy"


class TestNoHalfWrittenAccount:
    """Whatever stops the save, setup can run again afterwards."""

    @pytest.mark.parametrize("links", [True, False])
    @pytest.mark.parametrize("step", ["fsync", "publish"])
    @pytest.mark.parametrize("stop", [OSError(errno.ENOSPC, "No space left on device"), SystemExit])
    def test_stopped_save(self, path, monkeypatch, links, step, stop):
        def fail(*args, **kwargs):
            raise stop

        def refuse(*args, **kwargs):
            raise PermissionError(errno.EPERM, "Operation not permitted")

        with monkeypatch.context() as patch:
            if not links:
                patch.setattr(os, "link", refuse)
            if step == "fsync":
                patch.setattr(os, "fsync", fail)
            else:
                patch.setattr(os, "link" if links else "replace", fail)
                if links:
                    patch.setattr(os, "replace", fail)
            if stop is SystemExit:
                with pytest.raises(SystemExit):
                    security.save_credentials("admin", PASSWORD)
            else:
                assert not security.save_credentials("admin", PASSWORD)[0]
        assert not os.path.lexists(path)
        assert not security.is_setup_complete()
        assert leftovers(path) == []
        assert security.save_credentials("admin", PASSWORD)[0]

    def test_the_account_appears_complete_or_not_at_all(self, path, monkeypatch):
        """At no step on a disk without hard links does an incomplete file have the name."""
        seen = []
        for name in ("link", "replace", "fsync", "unlink"):
            real = getattr(os, name)

            def look(*args, _real=real, _name=name, **kwargs):
                seen.append(path.read_text() if path.exists() else None)
                if _name == "link":
                    raise PermissionError(errno.EPERM, "Operation not permitted")
                return _real(*args, **kwargs)

            monkeypatch.setattr(os, name, look)
        assert security.save_credentials("admin", PASSWORD)[0]
        assert seen and all(text is None or json.loads(text) for text in seen)


class TestFailuresAreLogged:
    @pytest.fixture
    def full_disk(self, monkeypatch):
        def fail(*args):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(os, "fsync", fail)

    def test_new_account(self, path, full_disk, caplog):
        ok, message = security.save_credentials("admin", PASSWORD)
        assert not ok and "container log" in message
        assert "No space left on device" in caplog.text
        assert PASSWORD not in caplog.text

    def test_upgrade(self, old_account, full_disk, caplog):
        before = old_account.read_bytes()
        assert security.load_credentials() == {}
        assert "No space left on device" in caplog.text
        assert "older version" in caplog.text
        assert old_account.read_bytes() == before

    def test_change_to_an_existing_account(self, path, monkeypatch, caplog):
        assert security.save_credentials("admin", PASSWORD)[0]

        def fail(*args):
            raise OSError(errno.EROFS, "Read-only file system")

        monkeypatch.setattr(os, "fsync", fail)
        assert not security.revoke_all_sessions()
        assert "Read-only file system" in caplog.text

    def test_the_same_failure_is_not_logged_on_every_request(self, old_account, full_disk, caplog):
        for _ in range(20):
            security.load_credentials()
        assert caplog.text.count("No space left on device") == 1

    def test_an_existing_account_is_no_failure(self, path, caplog):
        assert security.save_credentials("admin", PASSWORD)[0]
        assert not security.save_credentials("other", PASSWORD)[0]
        assert "could not" not in caplog.text

    def test_sign_in_says_busy_and_not_wrong_password(self, old_account, full_disk):
        right = security.check_password("admin", PASSWORD, "10.0.0.1")
        wrong = security.check_password("admin", "wrong-pass-1", "10.0.0.1")
        assert right == wrong
        assert right.busy and not right.ok

    @pytest.mark.parametrize("command", [["reset-password", "--generate"], ["unlock"]])
    def test_admin_command_does_not_blame_the_file(self, old_account, full_disk, capsys, command):
        assert admin.main(command) == 1
        error = capsys.readouterr().err
        assert "could not be saved" in error
        assert "cannot be read" not in error
