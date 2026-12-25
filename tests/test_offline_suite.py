"""The guard in conftest.py that keeps the test suite on this machine."""

import os
import socket
import subprocess
import sys

import pytest
from curl_cffi import requests as curl_requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_requests_to_other_machines_are_refused(blocked_contacts):
    session = curl_requests.Session()
    with pytest.raises(AssertionError, match="tried to contact"):
        session.get("http://source.invalid/")
    with pytest.raises(AssertionError, match="tried to contact"):
        session.get("http://127.0.0.1:9/", proxy="http://proxy.invalid:8080")
    with pytest.raises(AssertionError, match="tried to contact"):
        session.get("http://127.0.0.1:9/", proxies={"http": "http://proxy.invalid:8080"})
    with pytest.raises(AssertionError, match="tried to look up"):
        socket.create_connection(("source.invalid", 80))
    with pytest.raises(AssertionError, match="tried to look up"):
        socket.gethostbyname("source.invalid")
    with socket.socket() as s:
        with pytest.raises(AssertionError, match="tried to connect"):
            s.connect(("192.0.2.1", 80))
        with pytest.raises(AssertionError, match="tried to connect"):
            s.connect_ex(("192.0.2.1", 80))
    with (
        pytest.raises(AssertionError, match="tried to connect"),
        socket.socket(type=socket.SOCK_DGRAM) as s,
    ):
        s.sendto(b"x", ("192.0.2.1", 53))
    assert len(blocked_contacts) == 8
    blocked_contacts.clear()


LEAKS = {
    "the reachability check hides the error": """
from src.core.egress_manager import EgressManager
from src.core.scraper import BindScraper

def test_probe():
    scraper = BindScraper(EgressManager(source="http://source.invalid"))
    scraper.base_url = "http://source.invalid"
    assert scraper.probe_target() == "unreachable"
""",
    "a thread hides the error": """
import socket, threading

def test_thread():
    def run():
        try:
            socket.create_connection(("source.invalid", 80))
        except Exception:
            pass
    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
""",
    "outside any test": """
import socket
try:
    socket.getaddrinfo("source.invalid", 80)
except AssertionError:
    pass
""",
}


@pytest.mark.parametrize("code", LEAKS.values(), ids=LEAKS.keys())
def test_a_hidden_contact_fails_the_run(tmp_path, code):
    test_file = tmp_path / "test_leak.py"
    test_file.write_text(code)
    command = [sys.executable, "-m", "pytest", "--no-cov", "-q", "-p", "tests.conftest"]
    command += ["-p", "no:cacheprovider", f"--rootdir={tmp_path}", str(test_file)]
    environment = {**os.environ, "BIND_DB_PATH": str(tmp_path / "bind.db")}
    result = subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "source.invalid" in result.stdout + result.stderr
