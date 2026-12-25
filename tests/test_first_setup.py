"""First-run setup through the real account and settings files."""

import json
import threading

import pytest
from src import rss_server, security
from src.config_manager import ConfigManager, LiveConfig

PASSWORD = "a-long-first-passphrase"


@pytest.fixture
def install(tmp_path, client, monkeypatch):
    """A data folder without an account; every file BIND writes goes there."""
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(tmp_path / "credentials.json"))
    monkeypatch.setattr(security, "get_security_log_path", lambda: str(tmp_path / "security.log"))
    monkeypatch.setattr(rss_server, "is_setup_complete", security.is_setup_complete)
    path = str(tmp_path / "config.env")
    monkeypatch.setattr(rss_server, "config_manager", ConfigManager(path))
    monkeypatch.setattr(rss_server, "live_config", LiveConfig(path, env={}))
    return tmp_path


def post_setup(client, **changes):
    token = client.get("/api/csrf-token").get_json()["csrf_token"]
    body = {
        "username": "owner",
        "password": PASSWORD,
        "confirm_password": PASSWORD,
        "setup_code": "TEST-CODE-1234",
        **changes,
    }
    return client.post("/api/setup", json=body, headers={"X-CSRF-Token": token})


class TestSettingsAreSavedFirst:
    def test_setup_that_cannot_save_settings_creates_no_account(self, install, client):
        # A folder in the lock file's place: no settings save can work.
        (install / "config.env.lock").mkdir()
        response = post_setup(client)
        assert response.status_code == 500
        assert "Nothing was saved" in response.get_json()["error"]
        assert "account was not created" in response.get_json()["error"]
        assert client.get("/api/setup/status").get_json()["setup_complete"] is False
        assert not (install / "credentials.json").exists()

    def test_setup_leaves_collection_off(self, install, client):
        assert post_setup(client).status_code == 200
        assert json.loads((install / "credentials.json").read_text())["username"] == "owner"
        assert rss_server.live_config.get_bool("SCRAPING_ENABLED") is False

    def test_setup_keeps_other_saved_settings(self, install, client):
        (install / "config.env").write_text("ABB_URL=http://source.example\nBIND_ALLOWED_IPS=::1\n")
        assert post_setup(client).status_code == 200
        saved = (install / "config.env").read_text()
        assert "ABB_URL=http://source.example\n" in saved
        assert "BIND_ALLOWED_IPS=::1\n" in saved

    @pytest.mark.parametrize("changes", [{"password": "short", "confirm_password": "short"}])
    def test_refused_account_changes_no_settings(self, install, client, changes):
        (install / "config.env").write_text("SCRAPING_ENABLED=true\n")
        assert post_setup(client, **changes).status_code == 400
        assert post_setup(client, username="x").status_code == 400
        assert (install / "config.env").read_text() == "SCRAPING_ENABLED=true\n"

    def test_two_setups_at_once_make_one_account(self, install, flask_app, monkeypatch):
        """Both pass the first check; the slower one must change nothing."""
        together = threading.Barrier(2, timeout=10)
        real = rss_server.check_new_account

        def meet(username, password):
            result = real(username, password)
            together.wait()
            return result

        monkeypatch.setattr(rss_server, "check_new_account", meet)
        answers = {}

        def run(name):
            answers[name] = post_setup(flask_app.test_client(), username=name)

        threads = [threading.Thread(target=run, args=(name,)) for name in ("first", "second")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        codes = {name: answer.status_code for name, answer in answers.items()}
        assert sorted(codes.values()) == [200, 400]
        account = json.loads((install / "credentials.json").read_text())
        assert codes[account["username"]] == 200
