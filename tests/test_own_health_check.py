"""The container's own check reads /health whatever the address list says."""

import pytest

NAS_ONLY = "192.168.1.50/32"


@pytest.fixture(autouse=True)
def restricted(monkeypatch, set_live_flag):
    """Only one computer on the network may use BIND; the container is not listed."""
    set_live_flag("BIND_IP_FILTER", "true")
    monkeypatch.setenv("BIND_ALLOWED_IPS", NAS_ONLY)


def get(client, path="/health", peer="127.0.0.1", **headers):
    return client.get(path, environ_base={"REMOTE_ADDR": peer}, headers=headers).status_code


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1"])
def test_the_container_can_read_its_own_health(client, peer):
    assert get(client, peer=peer) == 200


@pytest.mark.parametrize("path", ["/", "/feed.xml", "/api/me", "/health/", "/healthz"])
def test_nothing_else_is_opened(client, path):
    assert get(client, path) == 403


@pytest.mark.parametrize("peer", ["192.168.1.51", "172.17.0.1", "8.8.8.8"])
def test_other_machines_are_still_refused(client, peer):
    assert get(client, peer=peer) == 403


@pytest.mark.parametrize(
    "header",
    ["X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP", "X-Forwarded-Host", "Via"],
)
def test_a_visitor_through_a_proxy_on_the_same_machine_is_not_the_container(client, header):
    assert get(client, **{header: "203.0.113.9"}) == 403


def test_the_allowed_computer_still_gets_in(client):
    assert get(client, "/feed.xml", peer="192.168.1.50") == 200
