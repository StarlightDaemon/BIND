import logging
import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import curl_cffi.requests.exceptions as curl_exc
import requests.exceptions as requests_exc

logger = logging.getLogger("RetryEngine")

# Transient network failures that warrant in-layer retry with backoff.
# These are the *real* exception types raised by the two egress libraries
# (both are hard deps in requirements.txt). Neither subclasses the Python
# builtin ConnectionError/TimeoutError — requests/cloudscraper raise
# requests.exceptions.{ConnectionError,Timeout} (subclassing OSError), and
# curl_cffi raises its own curl_cffi.requests.exceptions.{ConnectionError,
# Timeout} (subclassing CurlError -> OSError). Their connect-refused, DNS,
# and timeout subclasses (ConnectTimeout, ReadTimeout, DNSError, ...) all
# derive from these, so the four named classes cover every transient case.
# The builtins are retained for direct-socket callers and the existing tests.
TRANSIENT_NETWORK_ERRORS: tuple[type[BaseException], ...] = (
    requests_exc.ConnectionError,
    requests_exc.Timeout,
    curl_exc.ConnectionError,
    curl_exc.Timeout,
    ConnectionError,
    TimeoutError,
)


# HTTP statuses that point at a proxy rather than at the requested document:
# proxy authentication, a gateway that could not reach the source, or the
# source refusing or rate-limiting the address the proxy sends from. Any other
# status means the proxy delivered the source's own answer (a missing page is
# the page's fault), so the proxy stays in rotation.
PROXY_FAULT_STATUSES: frozenset[int] = frozenset({403, 407, 429, 502, 504})


def http_status(exc: BaseException | None) -> int:
    """HTTP status carried by an exception's ``.response``, or 0 for none."""
    status = getattr(getattr(exc, "response", None), "status_code", 0)
    if isinstance(status, bool) or not isinstance(status, int):
        return 0
    return status


def is_proxy_fault(exc: BaseException | None) -> bool:
    """True when the last failed attempt through a proxy implicates the proxy.

    Transport failures (refused or dropped connections, timeouts, proxy
    errors) and other errors without an HTTP response count against the
    proxy, as does an unknown failure (``None``). An HTTP response counts
    against it only for the statuses in ``PROXY_FAULT_STATUSES``.
    """
    status = http_status(exc)
    if status:
        return status in PROXY_FAULT_STATUSES
    return True


class RetryDeferred(Exception):
    """The server requested a delay beyond the current fetch budget."""


@dataclass
class RetryConfig:
    max_attempts: int = 3
    base_delay: float = 2.0
    max_delay: float = 60.0
    retryable_status_codes: frozenset[int] = field(
        default_factory=lambda: frozenset({429, 500, 502, 503, 504})
    )


class RetryEngine:
    """
    Executes a callable with exponential backoff and full jitter.
    Classifies errors as: 429 rate-limited, retryable HTTP, permanent HTTP,
    transient network, or non-retryable (escalate immediately).
    Uses duck-typing on the exception's .response attribute to avoid
    coupling to a specific HTTP library's exception hierarchy.
    """

    def execute(
        self,
        fn: Callable[[], Any],
        config: RetryConfig,
        layer_name: str,
    ) -> Any:
        for attempt in range(1, config.max_attempts + 1):
            try:
                return fn()
            except Exception as e:
                response = getattr(e, "response", None)
                status = getattr(response, "status_code", 0)

                if status == 429:
                    if attempt == config.max_attempts:
                        return None
                    wait = self._parse_retry_after(response)
                    if wait is None:
                        wait = self._jitter(config.base_delay * (2**attempt), config.max_delay)
                    elif wait > config.max_delay:
                        # Do not hold the sole worker or retry this target early.
                        logger.warning("Retry-After exceeds the configured retry window")
                        raise RetryDeferred from e
                    logger.warning(
                        f"[{layer_name}] 429 rate-limited. "
                        f"Waiting {wait:.0f}s (attempt {attempt}/{config.max_attempts})"
                    )
                    time.sleep(wait)

                elif status in config.retryable_status_codes:
                    if attempt == config.max_attempts:
                        return None
                    delay = self._jitter(config.base_delay * (2**attempt), config.max_delay)
                    logger.warning(
                        f"[{layer_name}] HTTP {status} on attempt "
                        f"{attempt}/{config.max_attempts}. Backoff: {delay:.1f}s"
                    )
                    time.sleep(delay)

                elif status and status not in config.retryable_status_codes:
                    logger.warning(
                        f"[{layer_name}] Permanent HTTP {status}. Escalating to next layer."
                    )
                    return None

                elif isinstance(e, TRANSIENT_NETWORK_ERRORS):
                    if attempt == config.max_attempts:
                        return None
                    delay = self._jitter(config.base_delay * (2**attempt), config.max_delay)
                    logger.warning(
                        f"[{layer_name}] Transient {type(e).__name__} on attempt "
                        f"{attempt}/{config.max_attempts}. Backoff: {delay:.1f}s"
                    )
                    time.sleep(delay)

                else:
                    logger.warning(
                        f"[{layer_name}] Non-retryable error: "
                        f"{type(e).__name__}. Escalating to next layer."
                    )
                    return None

        return None

    @staticmethod
    def _jitter(delay: float, cap: float) -> float:
        """Full jitter: random value in [0, min(cap, delay)]."""
        return random.uniform(0, min(cap, delay))

    @staticmethod
    def _parse_retry_after(response: Any) -> float | None:
        if response is None:
            return None
        header = getattr(response.headers, "get", lambda k: None)("Retry-After")
        if header:
            try:
                delay = float(header)
                return delay if math.isfinite(delay) and delay >= 0 else None
            except ValueError:
                pass
        return None
