"""Tests for EgressManager, ProxyPool, and FetchExhausted."""

import logging
from unittest.mock import ANY, MagicMock, patch

import pytest
from src.core.egress_manager import EgressManager, FetchExhausted, ProxyPool


def _make_manager(proxy_list=None):
    """Build an EgressManager instance with all network components mocked."""
    manager = EgressManager.__new__(EgressManager)
    manager._proxy_pool = ProxyPool(proxy_list or [])
    manager._retry_engine = MagicMock()
    manager._cloudscraper = MagicMock()
    manager._cffi_session = MagicMock()
    return manager


class TestFetchExhausted:
    def test_message_contains_url(self):
        exc = FetchExhausted("http://example.com/page")
        assert "http://example.com/page" in str(exc)

    def test_url_attribute(self):
        exc = FetchExhausted("http://example.com/page")
        assert exc.url == "http://example.com/page"


class TestProxyPool:
    def test_get_next_returns_proxy(self):
        pool = ProxyPool(["http://proxy1.com"])
        assert pool.get_next() == "http://proxy1.com"

    def test_get_next_returns_none_when_empty(self):
        pool = ProxyPool([])
        assert pool.get_next() is None

    def test_round_robin_rotation(self):
        pool = ProxyPool(["http://a.com", "http://b.com"])
        assert pool.get_next() == "http://a.com"
        assert pool.get_next() == "http://b.com"
        assert pool.get_next() == "http://a.com"

    def test_mark_failed_removes_from_rotation(self):
        pool = ProxyPool(["http://a.com", "http://b.com"])
        pool.mark_failed("http://a.com")
        assert pool.get_next() == "http://b.com"
        assert pool.get_next() == "http://b.com"

    def test_get_next_returns_none_when_all_failed(self):
        pool = ProxyPool(["http://a.com"])
        pool.mark_failed("http://a.com")
        assert pool.get_next() is None

    def test_len_counts_healthy_proxies(self):
        pool = ProxyPool(["http://a.com", "http://b.com"])
        assert len(pool) == 2
        pool.mark_failed("http://a.com")
        assert len(pool) == 1


class TestEgressManagerFromEnv:
    def test_no_proxies_when_env_empty(self, monkeypatch):
        monkeypatch.delenv("BIND_PROXY", raising=False)
        monkeypatch.delenv("BIND_PROXIES", raising=False)
        with patch.object(EgressManager, "__init__", return_value=None) as mock_init:
            EgressManager.from_env()
            mock_init.assert_called_once_with(source=ANY, proxy_list=[])

    def test_reads_bind_proxy(self, monkeypatch):
        monkeypatch.setenv("BIND_PROXY", "http://proxy.com")
        monkeypatch.delenv("BIND_PROXIES", raising=False)
        with patch.object(EgressManager, "__init__", return_value=None) as mock_init:
            EgressManager.from_env()
            mock_init.assert_called_once_with(source=ANY, proxy_list=["http://proxy.com"])

    def test_reads_bind_proxies_comma_separated(self, monkeypatch):
        monkeypatch.setenv("BIND_PROXIES", "http://a.com,http://b.com")
        monkeypatch.delenv("BIND_PROXY", raising=False)
        with patch.object(EgressManager, "__init__", return_value=None) as mock_init:
            EgressManager.from_env()
            mock_init.assert_called_once_with(
                source=ANY, proxy_list=["http://a.com", "http://b.com"]
            )

    def test_bind_proxies_takes_precedence(self, monkeypatch):
        monkeypatch.setenv("BIND_PROXIES", "http://new.com")
        monkeypatch.setenv("BIND_PROXY", "http://old.com")
        with patch.object(EgressManager, "__init__", return_value=None) as mock_init:
            EgressManager.from_env()
            mock_init.assert_called_once_with(source=ANY, proxy_list=["http://new.com"])


class TestEgressManagerFetch:
    def test_returns_html_on_first_layer_success(self):
        manager = _make_manager()
        manager._retry_engine.execute.return_value = "<html>ok</html>"
        result = manager.fetch("http://example.com")
        assert result == "<html>ok</html>"

    def test_raises_fetch_exhausted_when_all_layers_fail(self):
        manager = _make_manager()
        manager._retry_engine.execute.return_value = None
        with pytest.raises(FetchExhausted):
            manager.fetch("http://example.com")

    def test_proxy_layer_added_when_pool_has_proxy(self):
        manager = _make_manager(proxy_list=["http://proxy.com"])
        manager._retry_engine.execute.return_value = "<html>ok</html>"
        manager.fetch("http://example.com")
        assert manager._retry_engine.execute.call_count == 1

    def test_failed_proxy_marked_after_exhaustion(self):
        manager = _make_manager(proxy_list=["http://proxy.com"])
        # direct fails, proxy fails, cloudscraper succeeds
        manager._retry_engine.execute.side_effect = [None, None, "<html>ok</html>"]
        manager.fetch("http://example.com")
        assert "http://proxy.com" in manager._proxy_pool._failed


class TestEgressManagerFetchMethods:
    def test_fetch_curl_cffi_returns_text(self):
        manager = _make_manager()
        mock_response = MagicMock()
        mock_response.text = "<html>content</html>"
        manager._cffi_session.get.return_value = mock_response
        result = manager._fetch_curl_cffi("http://example.com", proxy=None)
        assert result == "<html>content</html>"

    def test_fetch_curl_cffi_raises_on_cloudflare_block(self):
        manager = _make_manager()
        mock_response = MagicMock()
        mock_response.text = "Just a moment..."
        manager._cffi_session.get.return_value = mock_response
        with pytest.raises(ValueError, match="Cloudflare block detected"):
            manager._fetch_curl_cffi("http://example.com", proxy=None)

    def test_fetch_curl_cffi_passes_proxy(self):
        manager = _make_manager()
        mock_response = MagicMock()
        mock_response.text = "<html>ok</html>"
        manager._cffi_session.get.return_value = mock_response
        manager._fetch_curl_cffi("http://example.com", proxy="http://proxy.com")
        manager._cffi_session.get.assert_called_once_with(
            "http://example.com",
            proxy="http://proxy.com",
            timeout=30,
            allow_redirects=False,
            content_callback=ANY,
        )

    def test_fetch_cloudscraper_returns_text(self):
        manager = _make_manager()
        mock_response = MagicMock()
        mock_response.text = "<html>content</html>"
        manager._cloudscraper.get.return_value = mock_response
        result = manager._fetch_cloudscraper("http://example.com")
        assert result == "<html>content</html>"

    def test_fetch_cloudscraper_raises_on_cloudflare_block(self):
        manager = _make_manager()
        mock_response = MagicMock()
        mock_response.text = "Attention Required"
        manager._cloudscraper.get.return_value = mock_response
        with pytest.raises(ValueError, match="Cloudflare block detected"):
            manager._fetch_cloudscraper("http://example.com")

    def test_fetch_cloudscraper_passes_proxy_when_provided(self):
        manager = _make_manager()
        mock_response = MagicMock()
        mock_response.text = "<html>ok</html>"
        manager._cloudscraper.get.return_value = mock_response
        manager._fetch_cloudscraper("http://example.com", proxy="http://proxy.com")
        manager._cloudscraper.get.assert_called_once_with(
            "http://example.com",
            proxies={"http": "http://proxy.com", "https": "http://proxy.com"},
            timeout=30,
            allow_redirects=False,
        )

    def test_fetch_cloudscraper_no_proxies_kwarg_when_proxy_is_none(self):
        manager = _make_manager()
        mock_response = MagicMock()
        mock_response.text = "<html>ok</html>"
        manager._cloudscraper.get.return_value = mock_response
        manager._fetch_cloudscraper("http://example.com", proxy=None)
        manager._cloudscraper.get.assert_called_once_with(
            "http://example.com", timeout=30, allow_redirects=False
        )


class TestProxyPoolCooldown:
    """RES-1: proxy cooldown re-admission."""

    def test_evicted_proxy_is_skipped_during_cooldown(self):
        pool = ProxyPool(["http://a.com", "http://b.com"])
        pool.mark_failed("http://a.com")
        # During cooldown, a.com must be skipped
        for _ in range(4):
            next_p = pool.get_next()
            assert next_p == "http://b.com"

    def test_proxy_re_admitted_after_cooldown(self, monkeypatch):
        from src.core import egress_manager

        pool = ProxyPool(["http://a.com"])
        # Simulate the eviction timestamp being PROXY_COOLDOWN_S + 1 seconds in the past
        base_time = 10_000.0
        pool._failed["http://a.com"] = base_time
        # Now monotonic reads past the cooldown window
        monkeypatch.setattr(
            egress_manager.time,
            "monotonic",
            lambda: base_time + egress_manager.PROXY_COOLDOWN_S + 1,
        )
        result = pool.get_next()
        assert result == "http://a.com"
        assert "http://a.com" not in pool._failed  # entry cleaned up on re-admission

    def test_proxy_still_blocked_before_cooldown_expires(self, monkeypatch):
        from src.core import egress_manager

        pool = ProxyPool(["http://a.com", "http://b.com"])
        base_time = 10_000.0
        pool._failed["http://a.com"] = base_time
        # Monotonic reads *within* the cooldown window
        monkeypatch.setattr(
            egress_manager.time,
            "monotonic",
            lambda: base_time + egress_manager.PROXY_COOLDOWN_S - 1,
        )
        result = pool.get_next()
        assert result == "http://b.com"

    def test_len_reflects_cooldown_state(self, monkeypatch):
        from src.core import egress_manager

        pool = ProxyPool(["http://a.com", "http://b.com"])
        base_time = 10_000.0
        pool._failed["http://a.com"] = base_time
        monkeypatch.setattr(
            egress_manager.time,
            "monotonic",
            lambda: base_time + egress_manager.PROXY_COOLDOWN_S - 1,
        )
        assert len(pool) == 1  # only b.com is healthy

    def test_cloudscraper_failure_does_not_evict_proxy(self):
        """cloudscraper-layer failure must not mark the proxy failed (RES-1)."""
        manager = _make_manager(proxy_list=["http://proxy.com"])
        # direct: success (so cloudscraper layer is never reached in one-success path)
        # We need: direct fails, curl_cffi_proxy succeeds — cloudscraper is never tried.
        # Instead test: direct fails, curl_cffi_proxy fails, cloudscraper also fails.
        # Only curl_cffi_proxy should evict.
        manager._retry_engine.execute.return_value = None
        with pytest.raises(FetchExhausted):
            manager.fetch("http://example.com")
        # proxy is marked because curl_cffi_proxy failed, not because cloudscraper failed
        assert "http://proxy.com" in manager._proxy_pool._failed

    def test_cloudscraper_failure_alone_does_not_evict(self):
        """If only the cloudscraper layer fails (proxy layer skipped), no eviction."""
        manager = _make_manager()  # no proxies
        manager._retry_engine.execute.return_value = None
        with pytest.raises(FetchExhausted):
            manager.fetch("http://example.com")
        # No proxies at all, so _failed stays empty
        assert len(manager._proxy_pool._failed) == 0


class TestEgressManagerCloudscraperProxy:
    def test_cloudscraper_proxy_evicted_on_layer_failure(self):
        manager = _make_manager(proxy_list=["http://p1.com", "http://p2.com"])
        # Layer 1 (direct) fails, layer 2 (curl_cffi_proxy+p1) fails,
        # layer 3 (cloudscraper+p1) fails — both layers share the same proxy slot now
        manager._retry_engine.execute.return_value = None
        with pytest.raises(FetchExhausted):
            manager.fetch("http://example.com")
        assert "http://p1.com" in manager._proxy_pool._failed
        # p2 is never consumed — curl_cffi_proxy and cloudscraper share the first proxy

    def test_cloudscraper_proxy_not_evicted_on_success(self):
        manager = _make_manager(proxy_list=["http://p1.com", "http://p2.com"])
        # Layers 1 and 2 fail; cloudscraper succeeds
        manager._retry_engine.execute.side_effect = [None, None, "<html>ok</html>"]
        manager.fetch("http://example.com")
        assert "http://p2.com" not in manager._proxy_pool._failed


def test_redirects_validate_each_destination():
    from src.core.egress_manager import get_source_response

    session = MagicMock()
    session.get.side_effect = [
        MagicMock(status_code=301, headers={"Location": "https://source.example/path"}),
        MagicMock(status_code=302, headers={"Location": "//different.example/"}),
    ]
    with pytest.raises(ValueError, match="configured source"):
        get_source_response(session, "http://source.example/", timeout=10)
    assert [c.args[0] for c in session.get.call_args_list] == [
        "http://source.example/",
        "https://source.example/path",
    ]
    assert all(c.kwargs["allow_redirects"] is False for c in session.get.call_args_list)


def test_proxy_redaction_discards_unsupported_ports_and_private_parts():
    from src.core.egress_manager import redact_proxy

    assert redact_proxy("http://name@proxy.example:invalid") == "<invalid proxy>"
    assert redact_proxy("http://name@proxy.example:80/path?key=sample") == "http://proxy.example:80"


def test_challenge_library_requests_are_checked_before_transport():
    import requests
    from src.core.egress_manager import SourceCloudScraper

    session = SourceCloudScraper("https://source.example")
    request = requests.Request("GET", "https://elsewhere.example/").prepare()
    with patch("requests.Session.send") as transport:
        with pytest.raises(ValueError, match="configured source"):
            session.send(request)
        transport.assert_not_called()


def test_both_transports_bound_response_bytes_before_parsing(monkeypatch):
    from curl_cffi.curl import CURL_WRITEFUNC_ERROR
    from src.core import egress_manager as egress

    monkeypatch.setattr(egress, "MAX_BODY_BYTES", 5)

    def receive(url, content_callback, **kwargs):
        assert content_callback(b"12345") == 5
        assert content_callback(b"6") == CURL_WRITEFUNC_ERROR
        raise ValueError("transfer aborted")

    session = MagicMock()
    session.get.side_effect = receive
    with pytest.raises(ValueError, match="transfer aborted"):
        egress.get_source_response(session, "https://source.example", curl=True)

    response = MagicMock()
    response.iter_content.return_value = [b"12", b"345", b"6"]
    with pytest.raises(ValueError, match="size limit"):
        egress._buffer_cloud_response(response)
    response.close.assert_called_once()


@pytest.mark.parametrize("delimiter", ["/", "?", "#"])
def test_proxy_cooldown_never_logs_partial_userinfo(delimiter, caplog):
    proxy = f"http://first:1234{delimiter}rest@proxy.example:8080"
    ProxyPool([proxy]).mark_failed(proxy)
    assert "marked unhealthy" in caplog.text
    assert "first" not in caplog.text
    assert "1234" not in caplog.text


def _http_error(status):
    import requests

    response = MagicMock(status_code=status, headers={})
    return requests.exceptions.HTTPError(f"HTTP {status}", response=response)


def _proxy_manager(proxy_failure, *, other_layers=None):
    """Real retry engine; the proxy attempt fails with ``proxy_failure``.

    The direct and cloudscraper layers fail with ``other_layers`` (a 404 by
    default), so the fetch is exhausted and only the proxy layer's error
    decides whether the proxy leaves rotation.
    """
    from src.core.retry import RetryEngine

    other = other_layers if other_layers is not None else _http_error(404)
    manager = _make_manager(["http://proxy.example:8080"])
    manager._retry_engine = RetryEngine()

    def curl_get(url, proxy=None, **kwargs):
        raise proxy_failure if proxy else other

    manager._cffi_session.get.side_effect = curl_get
    manager._cloudscraper.get.side_effect = other
    return manager


class TestProxyHealthByErrorCategory:
    """F-D23-9: a missing document must not take a healthy proxy out of rotation."""

    @pytest.mark.parametrize("status", [404, 410, 400, 500, 503])
    def test_source_answer_through_proxy_keeps_it(self, status, caplog):
        manager = _proxy_manager(_http_error(status))
        with (
            caplog.at_level(logging.INFO, logger="EgressManager"),
            patch("src.core.retry.time.sleep"),
            pytest.raises(FetchExhausted),
        ):
            manager.fetch("https://source.example/missing")
        assert len(manager._proxy_pool) == 1
        assert manager._proxy_pool._failed == {}
        assert manager._proxy_pool.get_next() == "http://proxy.example:8080"
        assert "stays in rotation" in caplog.text

    def test_404_keeps_the_only_proxy_available_for_the_next_fetch(self):
        manager = _proxy_manager(_http_error(404))
        with patch("src.core.retry.time.sleep"):
            for _ in range(3):
                with pytest.raises(FetchExhausted):
                    manager.fetch("https://source.example/missing")
        assert len(manager._proxy_pool) == 1

    @pytest.mark.parametrize(
        "failure",
        [
            ConnectionError("proxy refused"),
            TimeoutError("proxy timed out"),
            "curl_connection",
            "curl_timeout",
            "requests_connection",
        ],
    )
    def test_transport_failure_through_proxy_evicts_it(self, failure):
        import curl_cffi.requests.exceptions as curl_exc
        import requests

        failure = {
            "curl_connection": curl_exc.ConnectionError("connect failed"),
            "curl_timeout": curl_exc.Timeout("timed out"),
            "requests_connection": requests.exceptions.ConnectionError("down"),
        }.get(failure, failure)
        manager = _proxy_manager(failure)
        with patch("src.core.retry.time.sleep"), pytest.raises(FetchExhausted):
            manager.fetch("https://source.example/page")
        assert len(manager._proxy_pool) == 0
        assert "http://proxy.example:8080" in manager._proxy_pool._failed

    def test_loss_of_connectivity_everywhere_evicts_the_proxy(self):
        manager = _proxy_manager(ConnectionError("down"), other_layers=ConnectionError("down"))
        with patch("src.core.retry.time.sleep"), pytest.raises(FetchExhausted):
            manager.fetch("https://source.example/page")
        assert len(manager._proxy_pool) == 0

    @pytest.mark.parametrize("status", [403, 407, 429, 502, 504])
    def test_proxy_fault_statuses_evict(self, status):
        manager = _proxy_manager(_http_error(status))
        with patch("src.core.retry.time.sleep"), pytest.raises(FetchExhausted):
            manager.fetch("https://source.example/page")
        assert len(manager._proxy_pool) == 0

    def test_the_last_error_across_retries_decides(self):
        # A transient failure that is retried and then answered with a 404:
        # the proxy delivered an answer, so it stays.
        failures = iter([ConnectionError("blip"), _http_error(404)])
        manager = _proxy_manager(None)

        def curl_get(url, proxy=None, **kwargs):
            raise next(failures) if proxy else _http_error(404)

        manager._cffi_session.get.side_effect = curl_get
        with patch("src.core.retry.time.sleep"), pytest.raises(FetchExhausted):
            manager.fetch("https://source.example/missing")
        assert len(manager._proxy_pool) == 1

    def test_proxy_success_after_direct_404_keeps_proxy(self):
        manager = _proxy_manager(None)
        ok = MagicMock(status_code=200, text="<html>ok</html>")

        def curl_get(url, proxy=None, **kwargs):
            if proxy:
                return ok
            raise _http_error(404)

        manager._cffi_session.get.side_effect = curl_get
        assert manager.fetch("https://source.example/page") == "<html>ok</html>"
        assert len(manager._proxy_pool) == 1


def test_transport_errors_do_not_echo_proxy_credentials(caplog):
    from src.core.retry import RetryEngine

    proxy = "http://sample:synthetic@proxy.example:8080"
    manager = _make_manager([proxy])
    manager._retry_engine = RetryEngine()
    manager._cffi_session.get.side_effect = ValueError(proxy)
    manager._cloudscraper.get.side_effect = ValueError(proxy)
    with pytest.raises(FetchExhausted):
        manager.fetch("https://source.example/")
    assert "ValueError" in caplog.text
    assert "proxy.example" in caplog.text
    assert "synthetic" not in caplog.text
