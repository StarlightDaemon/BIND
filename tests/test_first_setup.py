"""First-run setup through the real account and settings files."""

import json
import threading

import pytest
from src import bind, rss_server, security
from src.config_manager import ConfigManager, LiveConfig

PASSWORD = "a-long-first-passphrase"


@pytest.fixture
def install(tmp_path, client, monkeypatch):
    """A data folder without an account; every file BIND writes goes there."""
    monkeypatch.setattr(security, "CREDENTIALS_FILE", str(tmp_path / "credentials.json"))
    monkeypatch.setattr(security, "get_security_log_path", lambda: str(tmp_path / "security.log"))
    monkeypatch.setattr(rss_server, "is_setup_complete", security.is_setup_complete)
    monkeypatch.setattr("src.config_manager._reported_proxy", None)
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


OLD_SETTINGS = {
    "SCRAPE_INTERVAL": "10",
    "BIND_JOB_TIMEOUT": "1h",
    "BASE_URL": "bind.home",
    "ABB_URL": "source.invalid",
    "BIND_IP_FILTER": "yes",
    "BIND_AUTH_ENABLED": "on",
    "BIND_COOKIE_SECURE": "1",
    "BIND_PROXY": '"http://user:hidden-word@proxy.invalid:3128"',
    "BIND_PROXIES": "http://a.invalid:1,ftp://user:hidden,word@b.invalid:2",
    "BIND_ALLOWED_IPS": "192.168.1.0/99",
}


class TestOldInvalidSettings:
    """An old setting that BIND does not accept does not stop the account being created."""

    @pytest.mark.parametrize("key", OLD_SETTINGS)
    def test_the_account_is_created_and_the_setting_named(self, install, client, key, caplog):
        line = f"{key}={OLD_SETTINGS[key]}\n"
        (install / "config.env").write_text("# mine\n" + line + "SCRAPING_ENABLED=true\n")
        response = post_setup(client)
        assert response.status_code == 200
        assert json.loads((install / "credentials.json").read_text())["username"] == "owner"
        warnings = response.get_json()["warnings"]
        assert len(warnings) == 1 and key in warnings[0]
        assert "config.env" in response.get_json()["message"]
        assert key in caplog.text and "config.env" in caplog.text
        # Kept as it was, not replaced by a default, and collection is off.
        saved = (install / "config.env").read_text()
        assert line in saved
        assert "SCRAPING_ENABLED=false\n" in saved
        assert "hidden" not in response.get_data(as_text=True) + caplog.text
        assert "word" not in response.get_json()["message"]

    def test_every_setting_is_named_and_logged(self, install, client, caplog):
        (install / "config.env").write_text(
            "".join(f"{key}={value}\n" for key, value in OLD_SETTINGS.items())
        )
        response = post_setup(client)
        assert response.status_code == 200
        text = "\n".join(response.get_json()["warnings"])
        for key in OLD_SETTINGS:
            assert key in text
            assert any(key in record.getMessage() for record in caplog.records)

    def test_valid_settings_give_no_warning(self, install, client):
        (install / "config.env").write_text("SCRAPE_INTERVAL=45\nBIND_PROXY=socks5://p.invalid:1\n")
        assert post_setup(client).get_json() == {"ok": True}

    def test_a_refused_account_still_changes_nothing(self, install, client):
        (install / "config.env").write_text("SCRAPE_INTERVAL=10\nSCRAPING_ENABLED=true\n")
        assert post_setup(client, setup_code="WRONG").status_code == 403
        assert "SCRAPING_ENABLED=true" in (install / "config.env").read_text()
        assert not (install / "credentials.json").exists()


UNUSABLE_PROXIES = [
    '"http://proxy.invalid:3128"',
    "'http://proxy.invalid:3128'",
    "ftp://proxy.invalid:3128",
    "http:/proxy.invalid:3128",
    "http://",
    "http://user:secret@",
    "http://proxy.invalid:port",
    "proxy invalid",
    ",",
    "http://good.invalid:1,htp://bad.invalid:2",
]


class TestUnusableProxyMeansNoCollection:
    """BIND never collects without a proxy that its owner set but wrote wrongly."""

    @pytest.fixture
    def signed_in(self, install, client, monkeypatch):
        monkeypatch.setitem(rss_server.live_config.env_snapshot, "BIND_AUTH_ENABLED", "false")
        assert post_setup(client).status_code == 200
        return client

    def post(self, client, path, **body):
        token = client.get("/api/csrf-token").get_json()["csrf_token"]
        return client.post(path, json=body, headers={"X-CSRF-Token": token})

    @pytest.mark.parametrize("value", UNUSABLE_PROXIES)
    @pytest.mark.parametrize("key", ["BIND_PROXY", "BIND_PROXIES"])
    @pytest.mark.parametrize("pinned", [True, False])
    def test_the_collector_stays_off(self, install, monkeypatch, caplog, key, value, pinned):
        monkeypatch.setattr(bind, "is_setup_complete", lambda: True)
        path = install / "config.env"
        env = {"SCRAPING_ENABLED": "true"}
        if pinned:
            env[key] = value
        else:
            path.write_text(f"{key}={value}\n")
        config = LiveConfig(str(path), env=env)
        assert bind.collection_allowed(config) is False
        assert key in caplog.text
        assert "secret" not in caplog.text
        lines = len(caplog.records)
        assert bind.collection_allowed(config) is False
        assert len(caplog.records) == lines

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "http://p.invalid:1",
            "HTTPS://p.invalid",
            "socks5h://user:pa@ss/w#rd@p.invalid:1080",
            "socks4a://10.0.0.1:1",
            "http://[::1]:3128/",
            "p.invalid:3128",
            "http://a.invalid:1, socks5://b.invalid:2",
        ],
    )
    def test_a_usable_proxy_does_not_stop_it(self, install, monkeypatch, value):
        monkeypatch.setattr(bind, "is_setup_complete", lambda: True)
        for key in ("BIND_PROXY", "BIND_PROXIES"):
            config = LiveConfig(str(install / "config.env"), env={key: value})
            assert bind.collection_allowed(config) is True

    def test_only_the_proxy_in_use_counts(self, install, monkeypatch):
        monkeypatch.setattr(bind, "is_setup_complete", lambda: True)
        env = {"BIND_PROXY": '"x"', "BIND_PROXIES": "http://p.invalid:1"}
        assert bind.collection_allowed(LiveConfig(str(install / "config.env"), env=env)) is True

    def test_it_cannot_be_switched_on_until_the_proxy_is_corrected(self, install, signed_in):
        path = install / "config.env"
        path.write_text('BIND_PROXY="http://p.invalid:1"\nSCRAPING_ENABLED=false\n')
        answer = self.post(signed_in, "/api/scraping/enable")
        assert answer.status_code == 409
        assert "BIND_PROXY" in answer.get_json()["message"]
        assert "config.env" in answer.get_json()["message"]
        assert "SCRAPING_ENABLED=false" in path.read_text()
        assert signed_in.get("/api/stats").get_json()["target_probe"] is None

        path.write_text("BIND_PROXY=http://proxy.invalid:1\nSCRAPING_ENABLED=false\n")
        assert self.post(signed_in, "/api/scraping/enable").status_code == 200
        assert "SCRAPING_ENABLED=true" in path.read_text()

    def test_a_file_that_says_on_is_still_off(self, install, signed_in):
        (install / "config.env").write_text('BIND_PROXY="http://p.invalid:1"\n')
        assert self.post(signed_in, "/api/trigger-scrape").status_code == 409
        assert self.post(signed_in, "/api/scraping/enable").status_code == 409
        stats = signed_in.get("/api/stats").get_json()
        assert stats["scraping_enabled"] is False and stats["target_probe"] is None

    def test_other_old_settings_do_not_block_it(self, install, signed_in):
        (install / "config.env").write_text("SCRAPE_INTERVAL=10\nSCRAPING_ENABLED=false\n")
        assert self.post(signed_in, "/api/scraping/enable").status_code == 200
        assert "SCRAPE_INTERVAL=10\n" in (install / "config.env").read_text()

    def test_two_wrong_settings_can_be_corrected_one_after_the_other(self, install, signed_in):
        path = install / "config.env"
        path.write_text("SCRAPE_INTERVAL=10\nBASE_URL=bind.home\n")
        assert self.post(signed_in, "/api/settings", SCRAPE_INTERVAL="5").status_code == 400
        assert self.post(signed_in, "/api/settings", SCRAPE_INTERVAL="30").status_code == 200
        assert "BASE_URL=bind.home\n" in path.read_text()
        assert self.post(signed_in, "/api/settings", BASE_URL="http://bind.home").status_code == 200
        assert "SCRAPE_INTERVAL=30\n" in path.read_text()


@pytest.mark.parametrize("value", ["yes", "off", "0", '"false"', "flase"])
def test_an_unknown_word_leaves_the_ip_filter_on(install, value):
    config = LiveConfig(str(install / "config.env"), env={})
    (install / "config.env").write_text(f"BIND_IP_FILTER={value}\nBIND_AUTH_ENABLED={value}\n")
    assert config.get_bool("BIND_IP_FILTER") is True
    assert config.get_bool("BIND_AUTH_ENABLED") is True
