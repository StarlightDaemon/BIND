"""A POST sent by a page on another address is refused (Origin, else Referer)."""

import pytest

UNTRUSTED_PEER = {"REMOTE_ADDR": "192.168.1.50"}


@pytest.fixture
def events(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr("src.rss_server.log_security_event", lambda *args: seen.append(args))
    return seen


def _post(client, headers=None, environ=None):
    csrf = client.get("/api/csrf-token").get_json()["csrf_token"]
    return client.post(
        "/api/logout",
        headers={"X-CSRF-Token": csrf, **(headers or {})},
        environ_base=environ or {},
    )


def _refused(resp, events):
    assert resp.status_code == 403
    body = resp.get_json()
    assert body["ok"] is False
    assert "BASE_URL" in body["message"] and "BIND_TRUSTED_PROXIES" in body["message"]
    assert events and events[-1][0] == "ORIGIN_REJECTED"
    return events[-1]


def test_both_headers_absent_is_allowed(client, events):
    assert _post(client).status_code == 200
    assert not events


@pytest.mark.parametrize("origin", ["http://localhost", "https://localhost", "HTTP://LOCALHOST"])
def test_matching_origin_is_allowed(client, events, origin):
    # The scheme is not compared: TLS may end at a proxy in front of BIND.
    assert _post(client, {"Origin": origin}).status_code == 200


def test_matching_origin_with_port(client):
    csrf = client.get("/api/csrf-token", base_url="http://nas.lan:5050").get_json()["csrf_token"]
    resp = client.post(
        "/api/logout",
        base_url="http://nas.lan:5050",
        headers={"X-CSRF-Token": csrf, "Origin": "http://nas.lan:5050"},
    )
    assert resp.status_code == 200
    resp = client.post(
        "/api/logout",
        base_url="http://nas.lan:5050",
        headers={"X-CSRF-Token": csrf, "Origin": "http://nas.lan:5051"},
    )
    assert resp.status_code == 403


def test_mismatching_origin_is_refused(client, events):
    event = _refused(_post(client, {"Origin": "https://evil.example"}), events)
    assert "origin=https://evil.example" in event[3] and "path=/api/logout" in event[3]


def test_refused_before_the_csrf_token_is_checked(client, events):
    resp = client.post("/api/logout", headers={"Origin": "https://evil.example"})
    _refused(resp, events)


@pytest.mark.parametrize("origin", ["null", "NULL", " null "])
def test_origin_null_is_refused(client, events, origin):
    event = _refused(_post(client, {"Origin": origin}), events)
    assert "origin=null" in event[3]


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "localhost",
        "ftp://localhost",
        "http://",
        "http://localhost/",
        "http://localhost/path",
        "http://localhost?x",
        "http://user@localhost",
        "http://localhost:99999",
        "http://localhost:abc",
        "http://[::1",
        "http://localhost, http://localhost",
        "http://local host",
        "http://lőcalhost",
    ],
)
def test_malformed_origin_is_refused(client, events, origin):
    _refused(_post(client, {"Origin": origin}), events)


def test_origin_wins_over_a_matching_referer(client, events):
    resp = _post(client, {"Origin": "https://evil.example", "Referer": "http://localhost/settings"})
    _refused(resp, events)


class TestReferer:
    def test_matching_referer_is_allowed(self, client):
        assert _post(client, {"Referer": "http://localhost/settings?tab=1"}).status_code == 200

    def test_mismatching_referer_is_refused(self, client, events):
        event = _refused(_post(client, {"Referer": "https://evil.example/page"}), events)
        assert "referer=" in event[3]

    @pytest.mark.parametrize("referer", ["", "/settings", "about:blank", "http://local host/"])
    def test_malformed_referer_is_refused(self, client, events, referer):
        _refused(_post(client, {"Referer": referer}), events)


class TestForwardedHost:
    HEADERS = {"Origin": "https://bind.example", "X-Forwarded-Host": "bind.example"}

    def test_honoured_from_a_trusted_proxy(self, client):
        # The test client's peer is 127.0.0.1, trusted by default.
        assert _post(client, self.HEADERS).status_code == 200

    def test_first_entry_of_a_list(self, client):
        headers = {**self.HEADERS, "X-Forwarded-Host": "bind.example, inner:5050"}
        assert _post(client, headers).status_code == 200
        headers = {**self.HEADERS, "X-Forwarded-Host": "inner:5050, bind.example"}
        assert _post(client, headers).status_code == 403

    def test_ignored_from_anyone_else(self, client, events):
        _refused(_post(client, self.HEADERS, UNTRUSTED_PEER), events)

    def test_malformed_forwarded_host_does_not_match(self, client, events):
        headers = {"Origin": "https://bind.example", "X-Forwarded-Host": "user@bind.example"}
        _refused(_post(client, headers), events)


class TestBaseUrl:
    @pytest.mark.parametrize(
        ("base_url", "origin"),
        [
            ("https://bind.example", "https://bind.example"),
            ("https://bind.example/", "http://bind.example"),
            ("https://bind.example:443/bind", "https://bind.example"),
            ("http://bind.example:8080", "https://bind.example:8080"),
        ],
    )
    def test_base_url_host_is_accepted(self, client, set_live_flag, base_url, origin):
        set_live_flag("BASE_URL", base_url)
        assert _post(client, {"Origin": origin}, UNTRUSTED_PEER).status_code == 200

    def test_other_port_than_base_url_is_refused(self, client, events, set_live_flag):
        set_live_flag("BASE_URL", "https://bind.example")
        _refused(_post(client, {"Origin": "https://bind.example:8443"}, UNTRUSTED_PEER), events)

    def test_malformed_base_url_accepts_nothing_extra(self, client, events, set_live_flag):
        set_live_flag("BASE_URL", "not a url")
        _refused(_post(client, {"Origin": "https://bind.example"}, UNTRUSTED_PEER), events)


def test_get_is_not_checked(client):
    resp = client.get("/api/me", headers={"Origin": "https://evil.example"})
    assert resp.status_code == 200


def test_form_post_gets_plain_text(client, events):
    resp = client.post("/setup", headers={"Origin": "https://evil.example"})
    assert resp.status_code == 403
    assert resp.mimetype == "text/plain"
    assert "BASE_URL" in resp.get_data(as_text=True)


def test_ipv6_host(client):
    csrf = client.get("/api/csrf-token", base_url="http://[::1]:5050").get_json()["csrf_token"]
    resp = client.post(
        "/api/logout",
        base_url="http://[::1]:5050",
        headers={"X-CSRF-Token": csrf, "Origin": "http://[::1]:5050"},
    )
    assert resp.status_code == 200


class TestLogFlooding:
    """Refusals any visitor can cause are logged once a minute per address and type."""

    def test_origin_refusals_are_rate_limited(self, client, events):
        for _ in range(50):
            assert _post(client, {"Origin": "http://evil.example"}).status_code == 403
        assert [e[0] for e in events] == ["ORIGIN_REJECTED"]
        _post(client, {"Origin": "http://evil.example"}, {"REMOTE_ADDR": "192.168.1.51"})
        assert [e[0] for e in events] == ["ORIGIN_REJECTED", "ORIGIN_REJECTED"]

    def test_csrf_failures_are_rate_limited(self, client, events):
        for _ in range(50):
            assert client.post("/api/logout", headers={"X-CSRF-Token": "x"}).status_code == 403
        assert [e[0] for e in events] == ["CSRF_FAILED"]

    def test_the_two_types_are_limited_separately(self, client, events):
        _post(client, {"Origin": "http://evil.example"})
        client.post("/api/logout", headers={"X-CSRF-Token": "x"})
        assert [e[0] for e in events] == ["ORIGIN_REJECTED", "CSRF_FAILED"]

    def test_logged_path_is_trimmed(self, client, events):
        long_path = "/api/" + "a" * 600
        client.post(long_path, headers={"Origin": "http://evil.example"})
        client.post(long_path, headers={"X-CSRF-Token": "x"})
        assert len(events) == 2
        for event in events:
            path = event[3].split("path=", 1)[1]
            assert path == long_path[:128]


class TestJsonRefusals:
    """The page shows the server's own message for a refused /api/ POST."""

    def test_origin_refusal_is_json_with_message_and_error(self, client, events):
        resp = _post(client, {"Origin": "http://evil.example"})
        assert resp.status_code == 403 and resp.is_json
        body = resp.get_json()
        assert body["ok"] is False
        assert body["error"] == body["message"]
        assert "BASE_URL" in body["error"] and "BIND_TRUSTED_PROXIES" in body["error"]
        assert body.get("reason") != "csrf"  # the page must not retry it

    @pytest.mark.parametrize("headers", [{}, {"X-CSRF-Token": "wrong"}, {"X-CSRF-Token": "é"}])
    def test_csrf_refusal_is_json(self, client, events, headers):
        client.get("/api/csrf-token")
        resp = client.post("/api/logout", headers=headers)
        assert resp.status_code == 403 and resp.is_json
        body = resp.get_json()
        assert body["ok"] is False and body["reason"] == "csrf"
        assert body["error"] == body["message"] and "Reload the page" in body["message"]
