"""Rules for a new password: length, common passwords, the user name."""

import json

import pytest
from src import security
from src.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, validate_password


class TestLength:
    def test_shortest_allowed(self):
        assert validate_password("q" * 5 + "-" + "z" * 6) == (True, "")

    def test_one_too_short(self):
        ok, message = validate_password("x" * (PASSWORD_MIN_LENGTH - 1))
        assert not ok
        assert message == "Use at least 12 characters."

    def test_longest_allowed(self):
        assert validate_password("ab" * (PASSWORD_MAX_LENGTH // 2)) == (True, "")

    def test_one_too_long(self):
        ok, message = validate_password("a" * (PASSWORD_MAX_LENGTH + 1))
        assert not ok
        assert message == "Use at most 256 characters."

    def test_counts_characters_not_bytes(self):
        assert validate_password("ü" * PASSWORD_MIN_LENGTH)[0]


class TestCommonPasswords:
    def test_list_is_loaded_and_only_long_entries(self):
        words = security._load_common_passwords()
        assert len(words) > 400
        assert all(len(w) >= PASSWORD_MIN_LENGTH for w in words)
        assert all(w == w.lower() for w in words)
        assert not any(w.startswith("#") for w in words)
        assert security._load_common_passwords() is words

    @pytest.mark.parametrize("password", ["123456789012", "qwertyuiopasdfgh", "QwertyUIOPasdfgh"])
    def test_common_password_refused_any_case(self, password):
        words = security._load_common_passwords()
        assert password.lower() in words
        ok, message = validate_password(password)
        assert not ok
        assert message == ("This password is on a list of commonly used passwords. Choose another.")

    def test_file_carries_source_and_licence(self):
        with open(security.COMMON_PASSWORDS_FILE, encoding="utf-8") as f:
            head = f.read(4000)
        assert "SecLists" in head
        assert "MIT License" in head
        assert "Copyright (c) 2018 Daniel Miessler" in head

    def test_missing_list_still_applies_length(self, monkeypatch, tmp_path, caplog):
        monkeypatch.setattr(security, "_common_passwords", None)
        monkeypatch.setattr(security, "COMMON_PASSWORDS_FILE", str(tmp_path / "missing.txt"))
        assert validate_password("123456789012") == (True, "")
        assert not validate_password("short")[0]
        assert "could not be read" in caplog.text


class TestUserName:
    @pytest.mark.parametrize("password", ["my-admin-house-1", "ADMIN-and-more-1", "xxadminxxxxx"])
    def test_containing_user_name_refused(self, password):
        ok, message = validate_password(password, "admin")
        assert not ok
        assert message == "The password must not contain the user name. Choose another."

    def test_other_name_is_fine(self):
        assert validate_password("my-admin-house-1", "owner") == (True, "")


class TestWhereRulesApply:
    @pytest.fixture
    def path(self, tmp_path, monkeypatch):
        path = tmp_path / "credentials.json"
        monkeypatch.setattr(security, "CREDENTIALS_FILE", str(path))
        monkeypatch.setattr(security, "log_security_event", lambda *args: None)
        return path

    def test_setup_refuses_user_name_in_password(self, path):
        ok, message = security.save_credentials("owner", "the-owner-pass-1")
        assert not ok
        assert "user name" in message
        assert not path.exists()

    def test_setup_refuses_common_password(self, path):
        assert not security.save_credentials("owner", "123456789012")[0]

    def test_change_refuses_user_name_without_using_an_attempt(self, path):
        assert security.save_credentials("owner", "Secure1!Staple")[0]
        ok, message, status = security.change_password("Secure1!Staple", "new-owner-pass-1")
        assert (ok, status) == (False, 400)
        assert "user name" in message
        assert json.loads(path.read_text())["failed_attempts"] == 0

    def test_existing_short_password_still_signs_in(self, path):
        record = {
            "version": 3,
            "username": "owner",
            "password_hash": security.generate_password_hash("short1!"),
            "failed_by_ip": {},
            "failed_attempts": 0,
        }
        path.write_text(json.dumps(record))
        assert security.check_password("owner", "short1!", "10.0.0.1").ok
