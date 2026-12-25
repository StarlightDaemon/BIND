"""A settings file that cannot be read keeps collection off and nothing opens up."""

import itertools
import json
import logging
import os
import xml.etree.ElementTree as ET

import pytest
import schedule
from src import rss_server, security
from src.bind import DaemonContext, collection_allowed, loop_tick, scraper_signature
from src.config_manager import ConfigManager, LiveConfig
from src.core.scraper import BindScraper
from src.core.tracker_manager import TrackerManager

GOOD = (
    "ABB_URL=http://source.invalid\n"
    "SCRAPE_INTERVAL=45\n"
    "SCRAPING_ENABLED=true\n"
    "BIND_PROXY=http://proxy.invalid:3128\n"
    "BIND_ALLOWED_IPS=192.168.1.50/32\n"
)


_times = itertools.count(1)


def write(path, content):
    """Write in place, each time with a new modification time.

    Two writes in one test can fall into one tick of the file system's clock.
    """
    path.write_bytes(content)
    os.utime(path, (next(_times),) * 2)


def damage_text(path):
    write(path, GOOD.encode().replace(b"SCRAPE", b"\xff\xfeRAPE"))


def damage_zeros(path):
    """What a power cut can leave: the right size, filled with zeros."""
    write(path, b"\0" * len(GOOD))


def damage_empty(path):
    write(path, b"")


def damage_not_a_file(path):
    path.unlink(missing_ok=True)
    path.mkdir()


def damage_dangling_link(path):
    path.unlink(missing_ok=True)
    path.symlink_to(path.parent / "gone.env")


def repair(path):
    if path.is_dir() and not path.is_symlink():
        path.rmdir()
    elif path.is_symlink():
        path.unlink()
    write(path, GOOD.encode())


DAMAGE = [damage_text, damage_zeros, damage_empty, damage_not_a_file, damage_dangling_link]
every_damage = pytest.mark.parametrize("damage", DAMAGE, ids=lambda f: f.__name__)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "config.env"


@pytest.fixture
def web(path, client, monkeypatch):
    """The web server on the settings file ``path``, with nothing set on the container."""
    config = LiveConfig(str(path), env={"BIND_AUTH_ENABLED": "false"})
    monkeypatch.setattr(rss_server, "live_config", config)
    monkeypatch.setattr(security, "live_config", config)
    monkeypatch.setattr(rss_server, "config_manager", ConfigManager(str(path)))
    monkeypatch.delenv("BIND_ALLOWED_IPS", raising=False)
    return client


def post(client, url, body, address="127.0.0.1"):
    where = {"REMOTE_ADDR": address}
    token = client.get("/api/csrf-token", environ_base=where).get_json()["csrf_token"]
    return client.post(url, json=body, headers={"X-CSRF-Token": token}, environ_base=where)


class TestCollection:
    @every_damage
    def test_stays_off_when_the_file_is_damaged_at_start(self, path, damage):
        damage(path)
        config = LiveConfig(str(path), env={})
        assert config.get_bool("SCRAPING_ENABLED") is False
        assert collection_allowed(config) is False
        repair(path)
        assert collection_allowed(config) is True

    @every_damage
    def test_stops_when_the_file_is_damaged_later(self, path, damage):
        write(path, GOOD.encode())
        config = LiveConfig(str(path), env={})
        assert collection_allowed(config) is True
        damage(path)
        assert collection_allowed(config) is False
        repair(path)
        assert collection_allowed(config) is True

    def test_a_container_variable_does_not_switch_it_on(self, path):
        """The proxy and the source address are unknown, whatever the variable says."""
        damage_text(path)
        config = LiveConfig(str(path), env={"SCRAPING_ENABLED": "true"})
        assert config.get_bool("SCRAPING_ENABLED") is False

    def test_other_values_stay_as_last_read(self, path):
        write(path, GOOD.encode())
        config = LiveConfig(str(path), env={})
        assert config.get("BIND_PROXY") == "http://proxy.invalid:3128"
        damage_zeros(path)
        assert config.get("BIND_PROXY") == "http://proxy.invalid:3128"
        assert config.get_int("SCRAPE_INTERVAL") == 45

    def test_a_missing_file_still_means_the_defaults(self, path):
        config = LiveConfig(str(path), env={})
        assert config.get_bool("SCRAPING_ENABLED") is True
        assert config.problem() is None

    def test_a_byte_order_mark_and_windows_line_ends_are_not_damage(self, path):
        write(path, b"\xef\xbb\xbf" + GOOD.replace("\n", "\r\n").encode())
        config = LiveConfig(str(path), env={})
        assert config.get("ABB_URL") == "http://source.invalid"
        assert config.problem() is None

    def test_the_first_run_after_a_repair_uses_the_repaired_proxy(self, path, tmp_path):
        """The scraper built from unknown settings must not be the one that runs."""
        damage_text(path)
        config = LiveConfig(str(path), env={})
        built, used = [], []

        def rebuild():
            built.append(config.get("BIND_PROXY"))
            return True

        ctx = DaemonContext(
            data_dir=str(tmp_path),
            interval=60,
            live_config=config,
            run_job=lambda: used.append(built[-1] if built else None),
            maybe_beat=lambda force=False: None,
            rebuild_scraper=rebuild,
            scraper_sig=scraper_signature(config),
        )
        # The repair lands between the daemon's two looks at the settings.
        real = config.get_bool

        def repaired_meanwhile(key):
            if key == "BIND_AUTH_ENABLED" and not used:
                repair(path)
            return real(key)

        config.get_bool = repaired_meanwhile
        try:
            loop_tick(ctx)
        finally:
            schedule.clear()
        assert used == ["http://proxy.invalid:3128"]

    def test_the_scraper_follows_the_settings_the_daemon_knows(self, path):
        write(path, GOOD.encode())
        config = LiveConfig(str(path), env={})
        config.get("ABB_URL")
        damage_zeros(path)
        scraper = BindScraper(config=config)
        assert scraper.base_url == "http://source.invalid"
        assert len(scraper.egress._proxy_pool) == 1


class TestAddressRestriction:
    @every_damage
    def test_a_damaged_file_never_lets_more_addresses_in(self, web, path, damage, set_live_flag):
        set_live_flag("BIND_IP_FILTER", "true")

        def status(address):
            return web.get("/feed.xml", environ_base={"REMOTE_ADDR": address}).status_code

        damage(path)
        # Which addresses were allowed is not known, so only the container
        # itself (docker exec) gets in.
        assert [status(a) for a in ("192.168.1.50", "192.168.1.51")] == [403, 403]
        assert status("127.0.0.1") == 200
        repair(path)
        assert [status(a) for a in ("192.168.1.50", "192.168.1.51")] == [200, 403]
        damage(path)
        assert [status(a) for a in ("192.168.1.50", "192.168.1.51")] == [200, 403]

    def test_the_refusal_says_why(self, web, path, set_live_flag):
        set_live_flag("BIND_IP_FILTER", "true")
        damage_text(path)
        answer = web.get("/", environ_base={"REMOTE_ADDR": "192.168.1.50"})
        assert "settings file" in answer.get_data(as_text=True)
        assert "log" in answer.get_data(as_text=True)

    def test_a_container_variable_still_decides(self, path, monkeypatch):
        monkeypatch.setenv("BIND_ALLOWED_IPS", "10.1.0.0/16")
        damage_text(path)
        assert LiveConfig(str(path), env={}).get_admin("BIND_ALLOWED_IPS") == "10.1.0.0/16"

    def test_sign_in_and_the_filter_are_on_until_the_file_is_read(self, path):
        write(path, (b"BIND_AUTH_ENABLED=false\nBIND_IP_FILTER=false\n"))
        write(path, path.read_bytes() + b"\xff\n")
        config = LiveConfig(str(path), env={})
        assert config.get_bool("BIND_AUTH_ENABLED") and config.get_bool("BIND_IP_FILTER")


class TestTheLog:
    def test_says_why_once_and_reports_the_recovery(self, path, caplog):
        damage_text(path)
        with caplog.at_level(logging.INFO, logger="ConfigManager"):
            for _ in range(3):
                LiveConfig(str(path), env={}).get("ABB_URL")
            (message,) = [r.getMessage() for r in caplog.records]
            assert str(path) in message and "line 2" in message and "UTF-8" in message
            assert "collects nothing" in message
            caplog.clear()
            config = LiveConfig(str(path), env={})
            config.get("ABB_URL")
            repair(path)
            config.get("ABB_URL")
            config.get("ABB_URL")
            (message,) = [r.getMessage() for r in caplog.records]
            assert "can be read again" in message

    def test_never_shows_what_is_in_the_file(self, path, caplog, capfd):
        write(path, b"BIND_PROXY=http://me:hunter2@proxy.invalid\n\xff\n")
        LiveConfig(str(path), env={}).get("ABB_URL")
        assert "hunter2" not in caplog.text
        assert "hunter2" not in "".join(capfd.readouterr())


class TestSaving:
    @every_damage
    def test_is_refused_and_leaves_the_file_alone(self, web, path, damage):
        damage(path)
        before = path.read_bytes() if path.is_file() else None
        # A save from a page that was loaded before the damage.
        for url, body in (
            ("/api/settings", {"SCRAPE_INTERVAL": "30"}),
            ("/api/scraping/enable", {}),
        ):
            answer = post(web, url, body)
            assert answer.status_code == 503, url
            assert "settings file" in answer.get_json()["message"]
        assert (path.read_bytes() if path.is_file() else None) == before
        assert path.is_symlink() == (damage is damage_dangling_link)
        repair(path)
        answer = post(web, "/api/settings", {"SCRAPE_INTERVAL": "30"}, address="192.168.1.50")
        assert answer.status_code == 200
        assert "SCRAPE_INTERVAL=30\n" in path.read_text()
        assert "BIND_ALLOWED_IPS=192.168.1.50/32\n" in path.read_text()

    def test_the_settings_page_gets_the_reason_instead_of_defaults(self, web, path):
        damage_text(path)
        answer = web.get("/api/settings")
        assert answer.status_code == 503
        assert "line 2" in answer.get_json()["message"]

    def test_setup_is_refused(self, web, path, tmp_path, monkeypatch):
        monkeypatch.setattr(security, "CREDENTIALS_FILE", str(tmp_path / "credentials.json"))
        monkeypatch.setattr(rss_server, "is_setup_complete", security.is_setup_complete)
        damage_text(path)
        password = "a-long-first-passphrase"
        body = {"username": "owner", "password": password, "confirm_password": password}
        answer = post(web, "/api/setup", body | {"setup_code": "TEST-CODE-1234"})
        assert answer.status_code == 500
        assert "line 2" in answer.get_json()["error"]
        assert not (tmp_path / "credentials.json").exists()

    def test_the_rest_of_the_page_keeps_working(self, web, path):
        damage_text(path)
        for url in ("/health", "/feed.xml", "/api/me", "/api/stats", "/api/magnets", "/api/logs"):
            assert web.get(url).status_code == 200, url
        assert web.get("/api/stats").get_json()["scraping_enabled"] is False

    @pytest.mark.parametrize("secure", ["true", "false"])
    def test_the_cookie_setting_is_read_after_the_repair(self, web, path, monkeypatch, secure):
        """A cookie that must be secure is not left open until the next restart."""
        monkeypatch.setitem(rss_server.app.config, "SESSION_COOKIE_SECURE", False)
        monkeypatch.setitem(rss_server._cookie_setting, "known", False)
        damage_text(path)
        web.get("/health")
        assert rss_server._cookie_setting["known"] is False
        write(path, f"BIND_COOKIE_SECURE={secure}\n".encode())
        web.get("/health")
        assert rss_server.app.config["SESSION_COOKIE_SECURE"] is (secure == "true")


class TestScrapingWords:
    ON = ["true", "TRUE", "1", "yes", "Yes", "on", " on ", '"true"', "'on'"]
    OFF = ["false", "False", "0", "no", "NO", "off", '"false"', "'0'"]
    UNKNOWN = ["maybe", "falsch", "-1", "2", "tru"]

    @pytest.mark.parametrize("where", ["container", "file"])
    @pytest.mark.parametrize(
        ("word", "on"),
        [(w, True) for w in ON] + [(w, False) for w in OFF + UNKNOWN],
    )
    def test_everywhere_it_is_read(self, path, where, word, on):
        env = {"SCRAPING_ENABLED": word} if where == "container" else {}
        if where == "file":
            write(path, (f"SCRAPING_ENABLED={word}\n").encode())
        config = LiveConfig(str(path), env=env)
        assert config.get_bool("SCRAPING_ENABLED") is on
        assert config.get("SCRAPING_ENABLED") == ("true" if on else "false")

    @pytest.mark.parametrize("line", ["", "SCRAPING_ENABLED=\n", "SCRAPING_ENABLED=  \n"])
    def test_blank_means_the_default(self, path, line):
        write(path, ("# settings\n" + line).encode())
        assert LiveConfig(str(path), env={}).get_bool("SCRAPING_ENABLED") is True

    @pytest.mark.parametrize("env", [{}, {"SCRAPING_ENABLED": "maybe"}])
    def test_an_unknown_word_is_reported_once(self, path, caplog, env):
        write(path, (b"SCRAPING_ENABLED=maybe\n"))
        config = LiveConfig(str(path), env=env)
        for _ in range(3):
            config.get_bool("SCRAPING_ENABLED")
        (record,) = [r for r in caplog.records if "SCRAPING_ENABLED" in r.getMessage()]
        assert "maybe" in record.getMessage() and "off" in record.getMessage()

    @pytest.mark.parametrize("word", ON + OFF)
    def test_other_settings_can_be_saved_beside_it(self, web, path, word):
        write(path, (f"SCRAPING_ENABLED={word}\n").encode())
        assert post(web, "/api/settings", {"SCRAPE_INTERVAL": "30"}).status_code == 200
        # Written the way every version understands.
        plain = "true" if word in self.ON else "false"
        assert f"SCRAPING_ENABLED={plain}\n" in path.read_text()

    @pytest.mark.parametrize("word", ["yes", "off", "1"])
    def test_saving_a_word(self, web, path, word):
        assert post(web, "/api/settings", {"SCRAPING_ENABLED": word}).status_code == 200
        plain = "true" if word in self.ON else "false"
        assert f"SCRAPING_ENABLED={plain}\n" in path.read_text()

    def test_saving_an_unknown_word_is_refused(self, web, path):
        answer = post(web, "/api/settings", {"SCRAPING_ENABLED": "maybe"})
        assert answer.status_code == 400
        assert not path.exists()

    @pytest.mark.parametrize("word", ["off", "0", "no"])
    def test_begin_archiving_switches_it_on(self, web, path, word):
        write(path, (f"SCRAPING_ENABLED={word}\n").encode())
        assert post(web, "/api/scraping/enable", {}).status_code == 200
        assert "SCRAPING_ENABLED=true\n" in path.read_text()

    def test_begin_archiving_says_when_the_container_forbids_it(self, web, monkeypatch):
        monkeypatch.setitem(rss_server.live_config.env_snapshot, "SCRAPING_ENABLED", "off")
        assert post(web, "/api/scraping/enable", {}).status_code == 409

    @pytest.mark.parametrize("key", ["BIND_AUTH_ENABLED", "BIND_IP_FILTER"])
    @pytest.mark.parametrize("word", ["0", "no", "off", "False "])
    def test_the_protection_switches_only_know_false(self, path, key, word):
        """Reading more words here would quietly remove protection on an upgrade."""
        write(path, (f"{key}={word}\n").encode())
        config = LiveConfig(str(path), env={})
        assert config.get_bool(key) is (word.strip().lower() != "false")


class TestTrackers:
    @pytest.mark.parametrize(
        "content",
        [
            b"\xff\xfe[]",
            b"\0" * 64,
            b"",
            b"[" * 100_000,
            b'{"a": 1}',
            b'["udp://tracker.invalid:1/\\ud800"]',
            b'["udp://tracker.invalid:1/\\u0000"]',
            b"[" + b"9" * 5000 + b"]",
        ],
        ids=["bytes", "zeros", "empty", "nested", "object", "surrogate", "control", "number"],
    )
    def test_a_damaged_list_does_not_break_the_feed(
        self, client, fresh_store, tmp_path, monkeypatch, content, caplog
    ):
        (tmp_path / "trackers.json").write_bytes(content)
        manager = TrackerManager(str(tmp_path))
        monkeypatch.setattr(rss_server, "tracker_manager", manager)
        fresh_store.add_magnet("a" * 40, "A Book", "2026-12-24")
        for _ in range(2):
            response = client.get("/feed.xml")
            assert response.status_code == 200
        assert len(ET.fromstring(response.data).findall("channel/item")) == 1
        assert manager.get_trackers() == TrackerManager.DEFAULT_TRACKERS
        problems = [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert len(problems) == 1 and "trackers.json" in problems[0].getMessage()

    def test_good_entries_beside_a_bad_one_are_used(self, tmp_path):
        good = "udp://tracker.invalid:1/announce"
        (tmp_path / "trackers.json").write_text(json.dumps([good, "udp://x\u0000", 7]))
        assert TrackerManager(str(tmp_path)).get_trackers() == [good]

    def test_a_list_cleared_on_purpose_stays_empty(self, tmp_path):
        (tmp_path / "trackers.json").write_text("[]")
        assert TrackerManager(str(tmp_path)).get_trackers() == []

    def test_a_file_that_may_not_be_read(self, tmp_path):
        file = tmp_path / "trackers.json"
        file.write_text("[]")
        os.chmod(file, 0)
        if os.access(file, os.R_OK):
            pytest.skip("this user may read everything")
        assert TrackerManager(str(tmp_path)).get_trackers() == TrackerManager.DEFAULT_TRACKERS
