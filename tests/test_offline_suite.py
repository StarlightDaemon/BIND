"""The guard in conftest.py that keeps the test suite on this machine."""

import socket

import pytest
from curl_cffi import requests as curl_requests


def test_requests_to_other_machines_are_refused():
    session = curl_requests.Session()
    with pytest.raises(AssertionError, match="tried to contact"):
        session.get("http://source.invalid/")
    with pytest.raises(AssertionError, match="tried to contact"):
        session.get("http://127.0.0.1:9/", proxy="http://proxy.invalid:8080")
    with pytest.raises(AssertionError, match="tried to look up"):
        socket.create_connection(("source.invalid", 80))
    with pytest.raises(AssertionError, match="tried to connect"), socket.socket() as s:
        s.connect(("192.0.2.1", 80))
