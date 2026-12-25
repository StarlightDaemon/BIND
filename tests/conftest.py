"""Shared pytest fixtures for BIND tests."""

import os
import socket
import sys
import tempfile
from urllib.parse import urlsplit

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Must be set before rss_server is imported so MagnetStore initialises against
# a valid path on a WAL-compatible filesystem.
_db_fd, _MODULE_DB_PATH = tempfile.mkstemp(suffix=".db", prefix="bind_test_module_")
os.close(_db_fd)
os.remove(_MODULE_DB_PATH)  # MagnetStore creates it fresh

os.environ.setdefault("BIND_DB_PATH", _MODULE_DB_PATH)
os.environ.setdefault("FLASK_SECRET_KEY", "testsecret")
os.environ.setdefault("BIND_AUTH_ENABLED", "false")
os.environ.setdefault("SCRAPING_ENABLED", "true")


def _on_this_machine(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return str(host).strip("[]") in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


# Every contact with another machine that the guard below refused. The code
# under test may catch the refusal like any network error, so raising is not
# enough: a test that leaves an entry here fails, and so does the whole run.
_blocked: list[str] = []


def _refuse(contact: str) -> None:
    _blocked.append(contact)
    raise AssertionError(f"A test tried to {contact}")


def _guard_the_network() -> None:
    """Refuse any request that would leave this machine, above all one to the source site.

    curl_cffi opens its own connections in C, so its requests are checked by
    address before they start; everything else goes through Python's resolver
    and sockets. The guard stays for the whole run, so a thread that outlives
    its test is still held back.
    """
    from curl_cffi import requests as curl_requests

    def check_requests(session_class):
        real_request = session_class.request

        def request(self, method, url, *args, **kwargs):
            proxies = [kwargs.get("proxy"), *(kwargs.get("proxies") or {}).values()]
            for address in (url, *proxies):
                if address and not _on_this_machine(urlsplit(address).hostname):
                    _refuse(f"contact {address}")
            return real_request(self, method, url, *args, **kwargs)

        session_class.request = request

    check_requests(curl_requests.Session)
    check_requests(curl_requests.AsyncSession)

    def check_lookup(name):
        real = getattr(socket, name)

        def lookup(host, *args, **kwargs):
            if host is not None and not _on_this_machine(host):
                _refuse(f"look up {host}")
            return real(host, *args, **kwargs)

        setattr(socket, name, lookup)

    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        check_lookup(name)

    def check_address(name):
        real = getattr(socket.socket, name)

        def reach(self, *args):
            # sendto() takes the address last, after the data and any flags.
            address = args[-1]
            if self.family in (socket.AF_INET, socket.AF_INET6) and not _on_this_machine(
                address[0]
            ):
                _refuse(f"connect to {address[0]}")
            return real(self, *args)

        setattr(socket.socket, name, reach)

    for name in ("connect", "connect_ex", "sendto"):
        check_address(name)


_guard_the_network()


@pytest.fixture
def blocked_contacts():
    """What the guard refused so far. A test of the guard itself clears the list."""
    return _blocked


@pytest.fixture(autouse=True)
def only_this_machine():
    """Fail a test that tried to contact another machine, even if the code hid the error."""
    yield
    if _blocked:
        contacts = "; ".join(_blocked)
        _blocked.clear()
        pytest.fail(f"The code under test tried to {contacts}")


def pytest_sessionfinish(session):
    """A contact outside any test, or from a thread that ran on, fails the run as well."""
    if _blocked:
        print(f"\nBlocked outside a test: {'; '.join(_blocked)}", file=sys.stderr)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture(autouse=True)
def no_reachability_check(monkeypatch):
    """The dashboard's check of the source site answers without contacting it."""
    monkeypatch.setattr("src.rss_server._probe_cache", {"result": None, "expires": float("inf")})


@pytest.fixture
def set_live_flag(monkeypatch):
    """Flip a managed config flag for the module-level LiveConfig instances.

    Wave 5-B precedence: managed keys present in os.environ at LiveConfig
    construction are snapshotted and win permanently, so monkeypatch.setenv
    after import has NO effect on src.rss_server / src.security. Tests flip
    flags by patching the env snapshot instead (auto-restored by monkeypatch),
    which models an operator-exported environment variable.
    """

    def _set(key: str, value: str) -> None:
        from src import rss_server, security

        monkeypatch.setitem(rss_server.live_config.env_snapshot, key, value)
        monkeypatch.setitem(security.live_config.env_snapshot, key, value)

    return _set


@pytest.fixture
def fresh_store(tmp_path):
    """Fresh, empty MagnetStore in a temp directory per test."""
    from src.core.storage import MagnetStore

    store = MagnetStore(str(tmp_path / "test.db"))
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def sample_html():
    return """
    <html>
    <body>
        <div class="post">
            <div class="postTitle">
                <a href="/audio-books/test-book-1/">Test Book 1</a>
            </div>
        </div>
        <div class="post">
            <div class="postTitle">
                <a href="/audio-books/test-book-2/">Test Book 2</a>
            </div>
        </div>
    </body>
    </html>
    """


@pytest.fixture
def sample_detail_html():
    return """
    <html>
    <body>
        <div class="postContent">
            <table>
                <tr><td>Info Hash:</td><td>abc123def456789012345678901234567890abcd</td></tr>
            </table>
        </div>
    </body>
    </html>
    """


@pytest.fixture
def flask_app():
    from src.rss_server import app

    app.config["TESTING"] = True
    return app


@pytest.fixture
def client(flask_app, fresh_store, monkeypatch):
    """Flask test client with a fresh, empty store injected."""
    monkeypatch.setattr("src.rss_server.store", fresh_store)
    return flask_app.test_client()


@pytest.fixture(autouse=True)
def fresh_security_log_limits(monkeypatch):
    """Each test starts with no rate-limited security events remembered."""
    from src import security

    monkeypatch.setattr(security, "_IP_BLOCKED_LAST_LOG", {})


@pytest.fixture(autouse=True)
def mock_setup_complete(monkeypatch):
    monkeypatch.setattr("src.rss_server.is_setup_complete", lambda: True)
    monkeypatch.setattr("src.bind.is_setup_complete", lambda: True)


@pytest.fixture(autouse=True)
def known_setup_code(monkeypatch):
    """The web server was started with the setup code TEST-CODE-1234."""
    from src import setup_code

    monkeypatch.setenv(setup_code.HASH_VARIABLE, setup_code.code_hash("TEST-CODE-1234"))
    monkeypatch.setattr("src.rss_server.wrong_setup_codes", setup_code.WrongCodes())


@pytest.fixture(autouse=True)
def cheap_password_hashing(monkeypatch):
    """Argon2id with tiny memory, so the suite stays fast.

    Production parameters are checked by a test that asks for
    ``real_password_hashing``. The dummy-hash cache is reset so no hash made
    with one parameter set is compared under the other.
    """
    from argon2 import PasswordHasher
    from argon2 import Type as Argon2Type
    from src import security

    monkeypatch.setattr(
        security,
        "_PASSWORD_HASHER",
        PasswordHasher(time_cost=1, memory_cost=8, parallelism=1, type=Argon2Type.ID),
    )
    monkeypatch.setattr(security, "_dummy_hashes", {})


@pytest.fixture
def real_password_hashing(monkeypatch):
    """Undo cheap_password_hashing for one test."""
    from src import security

    monkeypatch.setattr(security, "_PASSWORD_HASHER", security._PRODUCTION_HASHER)
    monkeypatch.setattr(security, "_dummy_hashes", {})


@pytest.fixture
def fake_session(monkeypatch):
    """Sign a test client in against an in-memory account record.

    ``src.rss_server.load_credentials`` returns a record with one live
    session, and the client's cookie carries that session. Returns the record
    so a test can change it (for example remove the session).
    """
    from datetime import datetime, timezone

    from src.security import session_version

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    record = {
        "username": "admin",
        "session_salt": "test",
        "session_epoch": "test",
        "sessions": {"test-sid": {"created_at": now, "last_seen_at": now}},
    }
    monkeypatch.setattr("src.rss_server.load_credentials", lambda: record)

    def _sign_in(client, csrf_token: str | None = None):
        with client.session_transaction() as sess:
            sess["sid"] = "test-sid"
            sess["binding"] = session_version(record)
            if csrf_token is not None:
                sess["csrf_token"] = csrf_token
        return record

    return _sign_in
