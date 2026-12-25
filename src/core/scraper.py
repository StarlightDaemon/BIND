import base64
import logging
import random
import re
import time
import xml.etree.ElementTree as ET
from html.entities import html5
from typing import Any

from bs4 import BeautifulSoup
from lxml import etree as lxml_etree  # type: ignore[import-untyped]

from src.config_manager import LiveConfig
from src.core.egress_manager import (
    EgressManager,
    FetchExhausted,
    PageGone,
    get_source_response,
    source_url,
)
from src.core.schema_monitor import SchemaHealthMonitor

logger = logging.getLogger("Scraper")

# Root elements of an RSS 2.0 (``rss``) or RSS 1.0 (``rdf:RDF``) document.
_FEED_ROOTS = ("rss", "RDF")

# The tolerant reader below meets text that anyone may have written, up to the
# size limit of a page. Its time must stay in proportion to that text: every
# pattern starts at a character that its own repeats cannot contain, and a
# search that found nothing is not made again further on.
_FEED_START = re.compile(r"<(?:[\w.-]++:)?(?:rss|RDF)\b")
_FEED_END = re.compile(r"</(?:[\w.-]++:)?(?:rss|RDF)\s*+>")
_ITEM_TAG = re.compile(r"</?(?:[\w.-]++:)?item\b")
_SECTION_START = re.compile(r"<!\[CDATA\[|<!--")
_SECTION_ENDS = {"<![CDATA[": "]]>", "<!--": "-->"}
_ATTRIBUTES = r"""(?:(?:[^<>"']|"[^"<]*+"|'[^'<]*+')*+|[^<>]*+)"""
_TITLE_OR_ITEM = re.compile(rf"<(/?)((?:[\w.-]++:)?(title|item))(?=[\s/>]){_ATTRIBUTES}>")
_DOCUMENT_TYPE = re.compile(r"<!DOCTYPE[^<>\[]*+(?:\[[^\]]*+\]\s*+)?>")
_STRAY_BRACKET = re.compile(r"<(?![/?!]?[A-Za-z_][^<>]*+>)")
_BARE_AMPERSAND = re.compile(r"&(?!#[0-9]++;|#[xX][0-9a-fA-F]++;|\w++;)")
_REFERENCE = re.compile(r"&(?!(?:amp|lt|gt|quot|apos);)(?:#([0-9]++)|#[xX]([0-9a-fA-F]++)|(\w++));")


def _as_text(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _without_sections(text: str) -> str:
    """The markup with CDATA sections as escaped text and without its comments.

    A section that is never closed is no section, and its marker is only text.
    """
    parts: list[str] = []
    unclosed: set[str] = set()
    position = 0
    while (start := _SECTION_START.search(text, position)) is not None:
        parts.append(text[position : start.start()])
        marker, position = start.group(), start.end()
        end = -1 if marker in unclosed else text.find(_SECTION_ENDS[marker], position)
        if end < 0:
            unclosed.add(marker)
            parts.append(_as_text(marker))
            continue
        if marker != "<!--":
            parts.append(_as_text(text[position:end]))
        position = end + 3
    parts.append(text[position:])
    return "".join(parts)


def _titles_as_text(markup: str) -> str:
    """The markup with whatever looks like a tag inside a title as plain text.

    A title ends at the closing tag that balances it, or else at its first
    closing tag within the same item. One that has neither is left alone.
    """
    parts: list[str] = []
    copied = 0
    opened: re.Match[str] | None = None
    first_end: re.Match[str] | None = None
    titles = items = 0
    item_seen = False
    for tag in _TITLE_OR_ITEM.finditer(markup):
        closing, name, kind = tag.groups()
        if tag.group().endswith("/>"):
            continue
        end = None
        if opened is None:
            if kind == "title" and not closing:
                opened, first_end, titles, items, item_seen = tag, None, 1, 0, False
            continue
        if kind == "item":
            item_seen = True
            items += -1 if closing else 1
            if items >= 0:
                continue
            end = first_end
        elif name == opened.group(2):
            titles += -1 if closing else 1
            if closing and first_end is None and not item_seen:
                first_end = tag
            if titles:
                continue
            end = tag
        else:
            continue
        if end is not None:
            parts.append(markup[copied : opened.end()])
            title = markup[opened.end() : end.start()]
            parts.append(title.replace("<", "&lt;").replace(">", "&gt;"))
            copied = end.start()
        opened = None
    parts.append(markup[copied:])
    return "".join(parts)


def _resolve_reference(match: re.Match[str]) -> str:
    """Keep a valid reference; an HTML one becomes the text it stands for."""
    decimal, hexadecimal, name = match.groups()
    if name:
        text = html5.get(f"{name};")
        return _as_text(match.group() if text is None else text)
    digits = (decimal or hexadecimal).lstrip("0") or "0"
    code = int(digits, 10 if decimal else 16) if len(digits) <= 7 else 0
    if code in (9, 10, 13) or 32 <= code < 0xD800 or 0xE000 <= code < 0xFFFE:
        return match.group()
    return match.group() if 0x10000 <= code <= 0x10FFFF else "\ufffd"


def _repair(text: str) -> str:
    """The feed with the flaws removed that would make a parser drop or invent something."""
    markup = _without_sections(text)
    # The document type before the feed says nothing about its items.
    start = _FEED_START.search(markup)
    declared = markup.find("<!DOCTYPE", 0, start.start() if start else 0)
    if declared >= 0 and (document_type := _DOCUMENT_TYPE.match(markup, declared)):
        markup = markup[: document_type.start()] + markup[document_type.end() :]
    markup = _titles_as_text(markup)
    markup = _STRAY_BRACKET.sub("&lt;", markup).replace("]]>", "]]&gt;")
    markup = _REFERENCE.sub(_resolve_reference, _BARE_AMPERSAND.sub("&amp;", markup))
    # After a flaw that is still there, the parser drops named references.
    for name, code in (("amp", 38), ("lt", 60), ("gt", 62), ("quot", 34), ("apos", 39)):
        markup = markup.replace(f"&{name};", f"&#{code};")
    return markup


def _feed_is_complete(markup: str) -> bool:
    """True when the feed's own closing tag follows its last item."""
    end = max((match.end() for match in _FEED_END.finditer(markup)), default=None)
    return end is not None and not _ITEM_TAG.search(markup, end)


def parse_feed(text: str) -> Any | None:
    """The feed's root element, or None when it is not a complete XML document.

    Real feeds carry small flaws (a bare ``&``, a control character, a line
    before the declaration), and one of them must not hide every item. When
    strict reading fails, a feed that has its closing tag is repaired and read
    again by a parser that skips what it cannot use. A feed without its closing
    tag was cut off on the way, which must not pass for a quiet day.
    """
    text = text.lstrip("\ufeff \t\r\n")
    try:
        return ET.fromstring(text)
    except ET.ParseError as error:
        flaw = str(error)
    markup = _repair(text)
    if not _feed_is_complete(markup):
        return None
    logger.warning("The source feed is not valid XML (%s); reading what is usable.", flaw)
    parser = lxml_etree.XMLParser(
        recover=True, resolve_entities=False, no_network=True, load_dtd=False, encoding="utf-8"
    )
    try:
        return lxml_etree.fromstring(markup.encode("utf-8", "replace"), parser)
    except lxml_etree.XMLSyntaxError:
        return None


def _text_of(item: Any, name: str) -> str:
    """The text of an item's child element, without any markup inside it."""
    element = item.find(f"{{*}}{name}")
    return "" if element is None else "".join(element.itertext()).strip()


class FeedUnavailable(Exception):
    """The source feed could not be read, as opposed to a feed with no items."""

    UNAVAILABLE = "unavailable"  # no response after every egress path and retry
    MALFORMED = "malformed"  # a response, but not a usable RSS feed

    def __init__(self, reason: str, url: str) -> None:
        super().__init__(f"Source feed {reason}: {url}")
        self.reason = reason
        self.url = url


class CircuitBreaker:
    """Prevents hammering Cloudflare when fully blocked."""

    failures: int
    threshold: int
    cooldown: int
    last_failure: float | None
    is_open: bool

    def __init__(
        self,
        failure_threshold: int | None = None,
        cooldown_seconds: int | None = None,
        config: LiveConfig | None = None,
    ) -> None:
        config = config or LiveConfig()
        self.failures = 0
        # Precedence: Explicit Arg > LiveConfig (process-start env > config.env
        # > default). Read at instance creation — config.env is no longer
        # seeded into os.environ (ARCH-2/SEC-2).
        self.threshold = (
            failure_threshold
            if failure_threshold is not None
            else config.get_int("CIRCUIT_BREAKER_THRESHOLD")
        )
        self.cooldown = (
            cooldown_seconds
            if cooldown_seconds is not None
            else config.get_int("CIRCUIT_BREAKER_COOLDOWN")
        )

        self.last_failure: float | None = None
        self.is_open = False

    def record_success(self) -> None:
        """Reset circuit breaker on successful request."""
        self.failures = 0
        self.is_open = False

    def record_failure(self) -> None:
        """Track failures and open circuit if threshold exceeded."""
        self.failures += 1
        self.last_failure = time.time()
        if self.failures >= self.threshold:
            self.is_open = True
            logger.warning(f"⚠️ Circuit breaker OPEN. Pausing {self.cooldown}s...")

    def can_attempt(self) -> bool:
        """Check if we can attempt a request."""
        if not self.is_open:
            return True
        # Check if cooldown expired
        if self.last_failure and time.time() - self.last_failure > self.cooldown:
            logger.info("Circuit breaker RESET. Resuming...")
            self.is_open = False
            self.failures = 0
            return True
        return False


class BindScraper:
    # Network Configuration
    REQUEST_TIMEOUT = 30  # seconds - prevents indefinite hangs

    def __init__(
        self, egress_manager: EgressManager | None = None, config: LiveConfig | None = None
    ) -> None:
        # The daemon passes its own view of the settings, so that both always
        # agree, also while the settings file cannot be read.
        config = config or LiveConfig()
        self.circuit_breaker = CircuitBreaker(config=config)
        self.schema_monitor = SchemaHealthMonitor()
        # Read at instance creation via LiveConfig (env > config.env > default);
        # a changed ABB_URL applies to scrapers created after the change.
        self.base_url = config.get("ABB_URL")
        self.egress = egress_manager or EgressManager.from_env(source=self.base_url, config=config)

    def _get_page(self, url: str) -> str | None:
        """
        Fetch a page via the egress manager (three-layer waterfall with retry).
        Circuit breaker gates the entire attempt; only opens after all egress
        paths and all retries are exhausted. A page the source says does not
        exist raises PageGone and leaves the breaker as it was.
        """
        if not self.circuit_breaker.can_attempt():
            logger.error("⛔ Circuit breaker OPEN. Skipping request.")
            return None

        delay = random.uniform(2.0, 5.0)
        logger.debug(f"Sleeping for {delay:.2f}s...")
        time.sleep(delay)

        try:
            result = self.egress.fetch(url)
            self.circuit_breaker.record_success()
            return result
        except PageGone:
            raise
        except FetchExhausted:
            logger.error(f"All egress paths exhausted for {url}")
            self.circuit_breaker.record_failure()
            return None

    def extract_info_hash(self, detail_page_url: str) -> str | None:
        """
        Fetches a detail page and extracts the Info Hash using a ranked
        4-strategy waterfall. Each strategy outcome is recorded by the
        SchemaHealthMonitor for drift detection.

        Raises PageGone when the source says that the page does not exist.
        """
        try:
            detail_page_url = source_url(self.base_url, detail_page_url)
        except ValueError:
            logger.warning("Skipping detail link outside the configured source or malformed URL")
            return None

        html = self._get_page(detail_page_url)
        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")

        strategies: list[tuple[str, Any]] = [
            ("td_exact", self._parse_hash_table_td),
            ("th_exact", self._parse_hash_table_th),
            ("magnet_href", self._parse_hash_magnet_href),
            ("regex_fullpage", self._parse_hash_text_search),
        ]

        for strategy_name, strategy_fn in strategies:
            result = strategy_fn(soup, detail_page_url)
            if result:
                self.schema_monitor.record(detail_page_url, strategy_name, True)
                return str(result)

        logger.warning(f"All parse strategies failed for {detail_page_url}")
        self.schema_monitor.record(detail_page_url, None, False)
        return None

    def _parse_hash_table_td(self, soup: BeautifulSoup, url: str) -> str | None:
        """Primary: <td>Info Hash:</td> followed by sibling <td>."""
        hash_row = soup.find("td", string="Info Hash:")
        if hash_row:
            sibling = hash_row.find_next_sibling("td")
            if sibling:
                return self._ensure_hex(sibling.text.strip())
            logger.debug(f"[td_exact] Label found but no value cell on {url}")
        return None

    def _parse_hash_table_th(self, soup: BeautifulSoup, url: str) -> str | None:
        """Fallback 1: <th>Info Hash:</th> followed by sibling <td>."""
        hash_row = soup.find("th", string="Info Hash:")
        if hash_row:
            sibling = hash_row.find_next_sibling("td")
            if sibling:
                return self._ensure_hex(sibling.text.strip())
            logger.debug(f"[th_exact] Label found but no value cell on {url}")
        return None

    def _parse_hash_magnet_href(self, soup: BeautifulSoup, url: str) -> str | None:
        """Fallback 2: extract info hash from an existing magnet: link on the page."""
        for tag in soup.find_all("a", href=True):
            href = tag["href"]
            if isinstance(href, str) and href.startswith("magnet:"):
                match = re.search(r"urn:btih:([0-9a-fA-F]{40}|[A-Z2-7]{32})", href)
                if match:
                    return self._ensure_hex(match.group(1))
        return None

    def _parse_hash_text_search(self, soup: BeautifulSoup, url: str) -> str | None:
        """Fallback 3: regex scan of full page text for a 40-char hex info hash."""
        text = soup.get_text()
        match = re.search(r"\b([0-9a-fA-F]{40})\b", text)
        if match:
            return match.group(1).lower()
        return None

    def get_recent_books(self, *, raise_on_error: bool = False) -> list[dict[str, str]]:
        """Items of the source's RSS feed as ``{"title", "link"}`` dicts.

        An empty list means a readable feed with no items, unless the feed
        could not be read. With ``raise_on_error`` a feed that could not be
        fetched, or a response that is not an RSS feed (or whose every item
        lacks a title or link), raises ``FeedUnavailable`` instead of
        returning ``[]``, so a caller can tell a failure from a quiet day.
        Items missing a title or link are skipped either way.
        """
        rss_url = f"{self.base_url}/rss"
        try:
            xml = self._get_page(rss_url)
        except PageGone:
            # Without its feed the site is out of reach, whatever it answered.
            logger.error(f"The source has no feed at {rss_url}")
            self.circuit_breaker.record_failure()
            xml = None
        if xml is None:
            return self._feed_error(FeedUnavailable.UNAVAILABLE, rss_url, raise_on_error)

        root = parse_feed(xml)
        if root is None:
            return self._feed_error(FeedUnavailable.MALFORMED, rss_url, raise_on_error)
        kind = root.tag.rsplit("}", 1)[-1]
        if kind not in _FEED_ROOTS or (kind == "rss" and root.find("{*}channel") is None):
            return self._feed_error(FeedUnavailable.MALFORMED, rss_url, raise_on_error)

        entries = root.findall(".//{*}item")
        items = []
        for item in entries:
            title = _text_of(item, "title")
            link = (item.findtext("{*}link") or "").strip()
            if title and link:
                items.append({"title": title, "link": link})
            else:
                logger.warning("Skipping RSS item with missing title or link")

        if entries and not items:
            return self._feed_error(FeedUnavailable.MALFORMED, rss_url, raise_on_error)
        return items

    @staticmethod
    def _feed_error(reason: str, url: str, raise_on_error: bool) -> list[dict[str, str]]:
        error = FeedUnavailable(reason, url)
        if raise_on_error:
            raise error
        logger.warning("%s", error)
        return []

    def probe_target(self) -> str:
        """
        Makes a single direct GET to base_url to classify reachability.
        Bypasses the egress waterfall and circuit breaker — probe only.
        Returns one of: "reachable", "cloudflare_block", "unreachable", "wrong_content".
        """
        _CF_MARKERS = ("Just a moment...", "Attention Required", "cf-browser-verification")
        try:
            response = get_source_response(
                self.egress._cffi_session, self.base_url, curl=True, timeout=10
            )
            body: str = response.text
            snippet = body[:4096].lower()
            if any(m in body for m in _CF_MARKERS):
                return "cloudflare_block"
            if "audiobookbay" not in snippet:
                return "wrong_content"
            return "reachable"
        except Exception:
            return "unreachable"

    def _ensure_hex(self, bg_hash: str | None) -> str | None:
        """
        Converts Base32 to Hex if necessary (Research Section 3.3).
        """
        if not bg_hash:
            return None

        clean_hash = bg_hash.strip()

        # Already Hex
        if re.fullmatch(r"[0-9A-Fa-f]{40}", clean_hash):
            return clean_hash.lower()

        # Base32
        elif len(clean_hash) == 32:
            try:
                logger.info(f"Detected Base32 hash: {clean_hash}, converting to Hex.")
                return base64.b16encode(base64.b32decode(clean_hash)).decode("utf-8").lower()
            except ValueError:  # binascii.Error, or a letter outside ASCII
                logger.warning(f"Invalid Base32 hash encountered: {clean_hash}")
                return None

        return None
