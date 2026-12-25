from __future__ import annotations

import logging
import os
import time
from collections import deque
from collections.abc import Callable
from typing import Any, cast
from urllib.parse import urljoin, urlparse, urlunparse

import cloudscraper
from curl_cffi.curl import CURL_WRITEFUNC_ERROR

from src.config_manager import LiveConfig
from src.core.retry import RetryConfig, RetryDeferred, RetryEngine, http_status, is_proxy_fault

logger = logging.getLogger("EgressManager")


def redact_proxy(url: str) -> str:
    """Strip user:pass@ from a proxy URL for safe logging."""
    try:
        parsed = urlparse(url)
        # A raw /, ? or # in userinfo can make the parser treat part of
        # the password as the port. Never log an ambiguous authority.
        if url.count("@") != parsed.netloc.count("@"):
            return "<invalid proxy>"
        host = parsed.hostname
        if host is None:
            return "<invalid proxy>"
        if ":" in host:
            host = f"[{host}]"
        if parsed.port is not None:
            host += f":{parsed.port}"
        return urlunparse((parsed.scheme, host, "", "", "", ""))
    except ValueError:
        return "<invalid proxy>"


MAX_BODY_BYTES = 8 * 1024 * 1024
TIMEOUT = 30
MAX_RETRIES = 3
# Seconds a failed proxy is kept out of rotation before being re-admitted.
PROXY_COOLDOWN_S: float = float(os.environ.get("BIND_PROXY_COOLDOWN") or "1800")


def source_url(base: str, reference: str) -> str:
    """Resolve a feed link or redirect within the configured HTTP(S) origin."""
    if not reference or "\\" in reference or any(ord(ch) <= 32 for ch in reference):
        raise ValueError("Invalid source URL")
    url = urljoin(base, reference)
    origin, target = urlparse(base), urlparse(url)
    schemes = {"http": 80, "https": 443}
    if (
        not origin.hostname
        or target.hostname != origin.hostname
        or target.username is not None
        or target.scheme not in schemes
        or origin.scheme not in schemes
    ):
        raise ValueError("Link outside configured source")
    same_origin = target.scheme == origin.scheme and (
        target.port if target.port is not None else schemes[target.scheme]
    ) == (origin.port if origin.port is not None else schemes[origin.scheme])
    https_upgrade = (
        origin.scheme == "http"
        and origin.port in (None, 80)
        and target.scheme == "https"
        and target.port in (None, 443)
    )
    if not same_origin and not https_upgrade:
        raise ValueError("Link outside configured source")
    return url


def _curl_get(session: Any, url: str, **kwargs: Any) -> Any:
    # curl_cffi streaming queues incoming bytes on a worker. This synchronous
    # callback bounds decoded data before any response can be buffered.
    body = bytearray()

    def receive(chunk: bytes) -> int:
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            return int(CURL_WRITEFUNC_ERROR)
        body.extend(chunk)
        return len(chunk)

    response = session.get(url, content_callback=receive, **kwargs)
    response.content = bytes(body)
    return response


def _buffer_cloud_response(response: Any, **kwargs: Any) -> None:
    # requests runs response hooks before following redirects or returning the
    # response to cloudscraper's challenge parser.
    body = bytearray()
    try:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if len(body) + len(chunk) > MAX_BODY_BYTES:
                raise ValueError("Source response exceeds size limit")
            body.extend(chunk)
        response._content = bytes(body)
        response._content_consumed = True
    finally:
        response.close()


def get_source_response(session: Any, url: str, *, curl: bool = False, **kwargs: Any) -> Any:
    """Check the next destination before sending each request."""
    for _ in range(6):
        if curl:
            response = _curl_get(session, url, allow_redirects=False, **kwargs)
        else:
            response = session.get(url, allow_redirects=False, **kwargs)
        if response.status_code not in (301, 302, 303, 307, 308):
            return response
        url = source_url(url, response.headers.get("Location", ""))
    raise ValueError("Too many redirects")


class FetchExhausted(Exception):
    """Raised when all egress paths (direct, proxy, cloudscraper) fail for a URL."""

    def __init__(self, url: str) -> None:
        super().__init__(f"All egress paths exhausted for: {url}")
        self.url = url


class PageGone(FetchExhausted):
    """The source answered that the page does not exist (404 or 410)."""


class SourceBlocked(ValueError):
    """The source answered with a Cloudflare challenge instead of the page."""


def _page_is_gone(errors: list[BaseException]) -> bool:
    """True when a route was told the page does not exist and none was refused.

    A 403, a 429, a server error or a challenge page on any route means the
    404 may be the source's way of turning BIND away, not the page's absence.
    """
    statuses = [http_status(error) for error in errors]
    refused = any(isinstance(error, SourceBlocked) for error in errors) or any(
        status in (403, 429) or status >= 500 for status in statuses
    )
    return not refused and any(status in (404, 410) for status in statuses)


class ProxyPool:
    """Round-robin proxy rotation with timed cooldown eviction."""

    def __init__(self, proxies: list[str]) -> None:
        self._pool: deque[str] = deque(proxies)
        # Maps proxy URL → monotonic timestamp of eviction.
        self._failed: dict[str, float] = {}

    def _is_healthy(self, proxy: str) -> bool:
        """Return True if the proxy is healthy (never failed or cooldown expired)."""
        ts = self._failed.get(proxy)
        if ts is None:
            return True
        if time.monotonic() - ts >= PROXY_COOLDOWN_S:
            # Cooldown expired — re-admit and clean up the entry.
            del self._failed[proxy]
            return True
        return False

    def get_next(self) -> str | None:
        """Return the next healthy proxy, or None if none are available."""
        for _ in range(len(self._pool)):
            candidate = self._pool[0]
            self._pool.rotate(-1)
            if self._is_healthy(candidate):
                return candidate
        return None

    def mark_failed(self, proxy: str) -> None:
        """Evict a proxy from rotation for PROXY_COOLDOWN_S seconds."""
        self._failed[proxy] = time.monotonic()
        logger.warning(
            f"Proxy {redact_proxy(proxy)!r} marked unhealthy — "
            f"cooling down for {PROXY_COOLDOWN_S:.0f}s"
        )

    def __len__(self) -> int:
        return sum(1 for p in self._pool if self._is_healthy(p))


class SourceCloudScraper(cloudscraper.CloudScraper):  # type: ignore[misc]
    """Check the destination of challenge requests generated by the HTTP library."""

    def __init__(self, source: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.source = source
        self.hooks["response"].append(_buffer_cloud_response)

    def send(self, request: Any, **kwargs: Any) -> Any:
        source_url(self.source, request.url)
        kwargs["stream"] = True
        return super().send(request, **kwargs)


class EgressManager:
    """
    Manages all egress paths: direct curl_cffi, proxy curl_cffi, cloudscraper.
    Handles path selection, proxy rotation, and per-layer retry with backoff.
    Single responsibility: fetch HTML for a given URL.
    """

    def __init__(self, proxy_list: list[str] | None = None, *, source: str | None = None) -> None:
        from curl_cffi import requests as cffi_requests

        self._proxy_pool = ProxyPool(proxy_list or [])
        self._retry_engine = RetryEngine()
        self._cffi_session: Any = cffi_requests.Session(impersonate="chrome120")
        self._cloudscraper = SourceCloudScraper(
            source or LiveConfig().get("ABB_URL"),
            browser={"browser": "chrome", "platform": "windows", "desktop": True},
        )
        if proxy_list:
            logger.info(f"EgressManager: {len(proxy_list)} proxy(ies) configured")

    @classmethod
    def from_env(
        cls, *, source: str | None = None, config: LiveConfig | None = None
    ) -> EgressManager:
        """
        Factory: reads BIND_PROXIES (comma-separated list) with fallback to
        BIND_PROXY (single value), via LiveConfig (process-start env >
        config.env > default). Both keys are supported for backward
        compatibility. Read at call time — config.env is no longer seeded
        into os.environ (ARCH-2/SEC-2).
        """
        cfg = config or LiveConfig()
        raw = cfg.get("BIND_PROXIES") or cfg.get("BIND_PROXY") or ""
        proxies = [p.strip() for p in raw.split(",") if p.strip()]
        return cls(proxy_list=proxies, source=source or cfg.get("ABB_URL"))

    def fetch(self, url: str) -> str:
        """
        Attempt fetch via all available egress paths in order:
          1. curl_cffi direct
          2. curl_cffi + proxy (skipped if no healthy proxies in pool)
          3. cloudscraper

        Each path is retried up to MAX_RETRIES times with exponential backoff
        via RetryEngine before escalating to the next path.
        Raises FetchExhausted if every path on every retry fails, as its
        subclass PageGone when the source says that the page does not exist.

        A proxy leaves rotation only when its last failed attempt implicates
        it (see ``is_proxy_fault``): a transport failure does, while an HTTP
        answer such as 404 from the source, delivered through it, does not.
        """
        config = RetryConfig(max_attempts=MAX_RETRIES)
        proxy = self._proxy_pool.get_next()
        # Last error of the proxy layer, kept across its retries.
        proxy_error: list[BaseException | None] = [None]
        errors: list[BaseException] = []

        def noted(attempt: Callable[[], str]) -> Callable[[], str]:
            def run() -> str:
                try:
                    return attempt()
                except Exception as exc:
                    errors.append(exc)
                    raise

            return run

        def fetch_via_proxy() -> str:
            try:
                return self._fetch_curl_cffi(url, proxy=proxy)
            except Exception as exc:
                proxy_error[0] = exc
                raise

        layers: list[tuple[str, Any]] = [
            ("curl_cffi", lambda: self._fetch_curl_cffi(url, proxy=None)),
        ]
        if proxy:
            layers.append(("curl_cffi_proxy", fetch_via_proxy))
        layers.append(("cloudscraper", lambda: self._fetch_cloudscraper(url, proxy=proxy)))

        for layer_name, attempt_fn in layers:
            try:
                result = self._retry_engine.execute(noted(attempt_fn), config, layer_name)
            except RetryDeferred as exc:
                raise FetchExhausted(url) from exc
            if result is not None:
                logger.debug(f"✓ [{layer_name}] fetched {url}")
                return cast(str, result)
            logger.warning(f"[{layer_name}] all retries exhausted for {url}")
            # Only a curl_cffi_proxy failure reliably indicates a bad proxy.
            # cloudscraper failures are too noisy (JS-challenge mismatch, etc.)
            # to be attributed to the proxy.
            if layer_name == "curl_cffi_proxy" and proxy:
                if is_proxy_fault(proxy_error[0]):
                    self._proxy_pool.mark_failed(proxy)
                else:
                    logger.info(
                        "[curl_cffi_proxy] source answered HTTP %d through %s; "
                        "the proxy stays in rotation",
                        http_status(proxy_error[0]),
                        redact_proxy(proxy),
                    )

        raise PageGone(url) if _page_is_gone(errors) else FetchExhausted(url)

    def _fetch_curl_cffi(self, url: str, proxy: str | None) -> str:
        response = get_source_response(
            self._cffi_session, url, curl=True, proxy=proxy, timeout=TIMEOUT
        )
        cast(Any, response).raise_for_status()
        if "Just a moment..." in response.text or "Attention Required" in response.text:
            raise SourceBlocked("Cloudflare block detected")
        return str(response.text)

    def _fetch_cloudscraper(self, url: str, proxy: str | None = None) -> str:
        kwargs: dict[str, Any] = {"timeout": TIMEOUT}
        if proxy:
            kwargs["proxies"] = {"http": proxy, "https": proxy}
        response = get_source_response(self._cloudscraper, url, **kwargs)
        response.raise_for_status()
        if "Just a moment..." in response.text or "Attention Required" in response.text:
            raise SourceBlocked("Cloudflare block detected")
        return cast(str, response.text)
