"""First-run setup through the real account and settings files."""

import json
import threading

import pytest
from src import bind, rss_server, security
from src.config_manager import ConfigManager, LiveConfig
from src.core.egress_manager import EgressManager
from src.core.scraper import BindScraper
from src.core.tracker_manager import TrackerManager
from tests.source_site import source_site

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
    "http://",
    "http://user:secret@",
    "http://proxy.invalid:port",
    "proxy invalid",
    ",",
]


class TestUnusableProxy:
    """BIND collects without a proxy that is written wrongly, and says so."""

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
    def test_books_are_collected_directly(
        self, install, monkeypatch, caplog, fresh_store, key, value, pinned
    ):
        monkeypatch.setattr("src.core.scraper.time.sleep", lambda s: None)
        monkeypatch.setattr(bind, "is_setup_complete", lambda: True)
        with source_site() as site:
            site.feed([1, 2])
            site.books([1, 2])
            env = {"SCRAPING_ENABLED": "true", "ABB_URL": site.url}
            if pinned:
                env[key] = value
            else:
                (install / "config.env").write_text(f"{key}={value}\n")
            config = LiveConfig(str(install / "config.env"), env=env)
            assert bind.collection_allowed(config) is True
            trackers = TrackerManager(str(install))
            scraper = BindScraper(config=config)
            assert len(scraper.egress._proxy_pool) == 0
            outcome = bind.run_job(str(install), scraper, fresh_store, trackers)
        assert (outcome.result, outcome.saved, outcome.failed) == ("success", 2, 0)
        problem = config.proxy_problem()
        assert problem.startswith(
            f"{key} ({'set on the container' if pinned else 'in config.env'}) is not a valid"
        )
        assert "collects without the proxy" in problem
        assert "does not hide your address" in problem
        assert "proxy.invalid" not in problem and "secret" not in problem + caplog.text

    def test_the_usable_entries_of_a_list_are_used(self, install):
        value = 'http://a.invalid:1, "http://b.invalid:2", ftp://u:secret@c.invalid:3, d.invalid:4'
        config = LiveConfig(str(install / "config.env"), env={"BIND_PROXIES": value})
        pool = EgressManager.from_env(source="http://source.invalid", config=config)._proxy_pool
        assert list(pool._pool) == ["http://a.invalid:1", "d.invalid:4"]
        problem = config.proxy_problem()
        assert "BIND_PROXIES" in problem and "other entries only" in problem
        assert ".invalid" not in problem and "secret" not in problem

    @pytest.mark.parametrize(
        "value",
        [
            "",
            "http://p.invalid:1",
            "http://p.invalid:1/path",
            "HTTPS://p.invalid",
            "socks5h://user:pa@ss/w#rd@p.invalid:1080",
            "socks4a://10.0.0.1:1",
            "http://[::1]:3128/",
            "p.invalid:3128",
            "http://a.invalid:1, socks5://b.invalid:2",
        ],
    )
    def test_a_usable_proxy_is_kept_as_written(self, install, value):
        for key in ("BIND_PROXY", "BIND_PROXIES"):
            config = LiveConfig(str(install / "config.env"), env={key: value})
            assert config.proxy_problem() is None
            assert config.usable_proxies() == [p.strip() for p in value.split(",") if p]

    def test_only_the_proxy_in_use_counts(self, install):
        env = {"BIND_PROXY": '"x"', "BIND_PROXIES": "http://p.invalid:1"}
        assert LiveConfig(str(install / "config.env"), env=env).proxy_problem() is None

    def test_logged_at_start_and_on_a_change_only(self, install, monkeypatch, caplog):
        monkeypatch.setattr(bind, "is_setup_complete", lambda: True)
        monkeypatch.setattr(bind.schedule, "run_pending", lambda: None)
        path = install / "config.env"

        def save(line):
            path.write_text(f"{line}\nSCRAPING_ENABLED=false\n")

        def lines():
            return caplog.text.count("not a valid proxy URL")

        save('BIND_PROXY="http://p.invalid:1"')
        config = LiveConfig(str(path), env={})
        ctx = bind.DaemonContext(
            data_dir=str(install),
            interval=60,
            live_config=config,
            run_job=lambda: None,
            maybe_beat=lambda force=False: None,
            rebuild_scraper=lambda: True,
            scraper_sig=bind.scraper_signature(config),
        )
        bind.report_proxy_problem(ctx)
        for _ in range(3):
            bind.loop_tick(ctx)
        assert lines() == 1
        save("BIND_PROXY=ftp://p.invalid:12")
        for _ in range(3):
            bind.loop_tick(ctx)
        assert lines() == 2
        save("BIND_PROXY=ftp://p.invalid:12\nCIRCUIT_BREAKER_THRESHOLD=5")
        bind.loop_tick(ctx)
        save("BIND_PROXY=http://p.invalid:123")
        bind.loop_tick(ctx)
        assert lines() == 2

    def test_it_blocks_neither_collection_nor_a_saved_setting(self, install, signed_in):
        path = install / "config.env"
        path.write_text('BIND_PROXY="http://u:secret@p.invalid:1"\nSCRAPING_ENABLED=false\n')
        assert self.post(signed_in, "/api/scraping/enable").status_code == 200
        assert signed_in.get("/api/stats").get_json()["scraping_enabled"] is True
        saved = self.post(signed_in, "/api/settings", SCRAPE_INTERVAL="30")
        assert saved.status_code == 200
        shown = signed_in.get("/api/settings").get_json()["proxy_problem"]
        assert shown == saved.get_json()["proxy_problem"]
        assert "BIND_PROXY (in config.env)" in shown and "p.invalid" not in shown

        fixed = self.post(signed_in, "/api/settings", BIND_PROXY="http://p.invalid:1")
        assert fixed.status_code == 200 and fixed.get_json()["proxy_problem"] is None

    def test_nothing_is_collected_before_an_account_exists(self, install, monkeypatch):
        monkeypatch.setattr(bind, "is_setup_complete", lambda: False)
        env = {"BIND_PROXY": '"x"', "SCRAPING_ENABLED": "true"}
        assert bind.collection_allowed(LiveConfig(str(install / "config.env"), env=env)) is False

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
