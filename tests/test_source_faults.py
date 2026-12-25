"""Faults of the source site, read through the real fetching code (tests/source_site.py)."""

import time

import pytest
from src.bind import run_job
from src.core.egress_manager import MAX_BODY_BYTES, EgressManager, FetchExhausted, PageGone
from src.core.scraper import BindScraper, FeedUnavailable, parse_feed
from src.core.tracker_manager import TrackerManager
from tests.source_site import book_hash, source_site


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr("src.core.scraper.time.sleep", lambda s: None)
    monkeypatch.setattr("src.core.retry.time.sleep", lambda s: None)
    with source_site() as site:
        yield site


@pytest.fixture
def scraper(site):
    scraper = BindScraper(EgressManager(source=site.url))
    scraper.base_url = site.url
    return scraper


ITEM = "<item><title>{title}</title><link>{link}</link></item>"


class TestFlawedFeed:
    """Small flaws in the feed must not stop collection; a cut-off feed still must."""

    def read(self, site, scraper, items, *, start="", end="</channel></rss>"):
        site.pages["/rss"] = (
            200,
            f'{start}<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            f"<title>Audiobooks</title>{items}{end}",
        )
        return scraper.get_recent_books(raise_on_error=True)

    def test_stray_ampersand_keeps_every_item_title_and_link(self, site, scraper):
        books = self.read(
            site,
            scraper,
            ITEM.format(title="Tom & Jerry", link="/a/?x=1&y=2")
            + ITEM.format(title="Fish &amp; Chips", link="/b/")
            + ITEM.format(title="<![CDATA[Salt & Pepper &amp; Vinegar]]>", link="/c/"),
        )
        assert books == [
            {"title": "Tom & Jerry", "link": "/a/?x=1&y=2"},
            {"title": "Fish & Chips", "link": "/b/"},
            {"title": "Salt & Pepper &amp; Vinegar", "link": "/c/"},
        ]

    def test_html_entities_and_numeric_references(self, site, scraper):
        books = self.read(
            site,
            scraper,
            ITEM.format(title="Caf&eacute;&nbsp;Noir &#8211; &#x41; &unknown;", link="/a/"),
        )
        assert books == [{"title": "Café\xa0Noir – A &unknown;", "link": "/a/"}]

    def test_control_character_and_stray_angle_bracket(self, site, scraper):
        books = self.read(
            site,
            scraper,
            ITEM.format(title="Bad\x0bbyte", link="/a/") + ITEM.format(title="1 < 2", link="/b/"),
        )
        assert [b["link"] for b in books] == ["/a/", "/b/"]

    def test_undeclared_prefix(self, site, scraper):
        books = self.read(
            site,
            scraper,
            "<item><title>A</title><dc:creator>x</dc:creator><link>/a/</link></item>",
        )
        assert books == [{"title": "A", "link": "/a/"}]

    @pytest.mark.parametrize("start", ["\n", " \r\n\t", "\ufeff", "\ufeff\n"])
    def test_blank_space_before_the_declaration(self, site, scraper, start):
        books = self.read(site, scraper, ITEM.format(title="A", link="/a/"), start=start)
        assert books == [{"title": "A", "link": "/a/"}]

    def test_text_after_the_feed(self, site, scraper):
        books = self.read(
            site,
            scraper,
            ITEM.format(title="A", link="/a/"),
            end="</channel></rss>\n<script>var x = 1;</script>",
        )
        assert books == [{"title": "A", "link": "/a/"}]

    def test_tolerant_reading_is_logged(self, site, scraper, caplog):
        self.read(site, scraper, ITEM.format(title="Tom & Jerry", link="/a/"))
        assert "not valid XML" in caplog.text

    @pytest.mark.parametrize(
        "end",
        [
            "",
            "<item><title>Cut o",
            "</channel>",
            "<item><title>About &lt;/rss> & more",
            "<item><title><![CDATA[</rss>]]></title><link>/b",
        ],
    )
    def test_cut_off_feed_is_still_refused(self, site, scraper, end):
        with pytest.raises(FeedUnavailable) as caught:
            self.read(site, scraper, ITEM.format(title="Tom & Jerry", link="/a/"), end=end)
        assert caught.value.reason == FeedUnavailable.MALFORMED

    def test_a_document_type_cannot_expand_or_fetch_anything(self, site, scraper):
        site.pages["/secret"] = (200, "secret")
        site.pages["/rss"] = (
            200,
            f'<!DOCTYPE rss [<!ENTITY x SYSTEM "{site.url}/secret">]>'
            f"<rss><channel><item><title>A & &x;</title><link>/a/</link></item></channel></rss>",
        )
        books = scraper.get_recent_books(raise_on_error=True)
        assert "secret" not in str(books)
        assert site.count("/secret") == 0


class TestTitlesArePlainText:
    """A repaired feed keeps each title as written, and no title adds or changes a link."""

    @pytest.mark.parametrize(
        ("written", "stored"),
        [
            ("A <b Story", "A <b Story"),
            ("A <b> Story", "A <b> Story"),
            ("A <b>Story</b>", "A <b>Story</b>"),
            ("A </b> Story", "A </b> Story"),
            ("1 < 2 > 0", "1 < 2 > 0"),
            ("I <3 it", "I <3 it"),
            ("A <title> B", "A <title> B"),
            ("The <item> story", "The <item> story"),
            ("A ]]> B", "A ]]> B"),
            ("A <![CDATA[ B", "A <![CDATA[ B"),
            ("A <!-- B", "A <!-- B"),
            ("A<!-- note --> B", "A B"),
            ("Tom &AMP; Jerry", "Tom & Jerry"),
            ("&LT;b&GT; &QUOT;x&QUOT;", '<b> "x"'),
            ("&nvlt; x", "<\u20d2 x"),
            ("&amp;lt;b", "&lt;b"),
            ("&LT;/title&GT;&LT;link&GT;/x/&LT;/link&GT;", "</title><link>/x/</link>"),
            ("&#60;link&#62;/x/", "<link>/x/"),
            ("A <link>/x/</link> B", "A <link>/x/</link> B"),
            ("<![CDATA[A</title><link>/x/</link>]]>", "A</title><link>/x/</link>"),
            (
                "A <item><title>x</title><link>/x/</link></item> B",
                "A <item><title>x</title><link>/x/</link></item> B",
            ),
            ("A &#0;&#55296;&#x110000;&#99999999999; B", "A \ufffd\ufffd\ufffd\ufffd B"),
        ],
    )
    def test_title(self, site, scraper, written, stored):
        # The bare ampersand in the second title makes every case a repaired feed.
        site.pages["/rss"] = (
            200,
            "<rss><channel>"
            + ITEM.format(title=written, link="/a/")
            + ITEM.format(title="B & C", link="/b/")
            + "</channel></rss>",
        )
        assert scraper.get_recent_books(raise_on_error=True) == [
            {"title": stored, "link": "/a/"},
            {"title": "B & C", "link": "/b/"},
        ]

    def test_a_flaw_that_stays_does_not_change_later_titles(self, site, scraper):
        site.pages["/rss"] = (
            200,
            "<rss><channel></b>\x0b"
            + ITEM.format(title="A &amp; B &lt;c&gt; &quot;d&quot;", link="/a/?x=1&amp;y=2")
            + "</channel></rss>",
        )
        assert scraper.get_recent_books() == [{"title": 'A & B <c> "d"', "link": "/a/?x=1&y=2"}]

    def test_markup_in_the_title_of_a_valid_feed(self, site, scraper):
        site.pages["/rss"] = (
            200,
            "<rss><channel>"
            + ITEM.format(title="A <i>B</i> C<link>/x/</link>", link="/a/")
            + "</channel></rss>",
        )
        books = scraper.get_recent_books(raise_on_error=True)
        assert books == [{"title": "A B C/x/", "link": "/a/"}]

    def test_title_tag_with_attributes(self, site, scraper):
        site.pages["/rss"] = (
            200,
            '<rss><channel><item><title type="a>b">A & B</title><link>/a/</link></item>'
            "</channel></rss>",
        )
        assert scraper.get_recent_books() == [{"title": "A & B", "link": "/a/"}]

    def test_a_title_that_is_not_closed_does_not_reach_the_next_item(self, site, scraper):
        site.pages["/rss"] = (
            200,
            "<rss><channel><item><title>A<link>/a/</link></item>"
            + ITEM.format(title="B & C", link="/b/")
            + "</channel></rss>",
        )
        assert scraper.get_recent_books() == [{"title": "B & C", "link": "/b/"}]


LARGEST = MAX_BODY_BYTES

REPEATED = [
    "<![CDATA[",
    "<![CDATA[]]>",
    "<![CDATA[<!--",
    "]]>",
    "<!--",
    "<!---->",
    "<!-- --",
    "<",
    "</",
    "</a:",
    "</rss ",
    "</rss>",
    "<?",
    "<!DOCTYPE [",
    "&",
    "&a",
    "&#1",
    "&#1;",
    "&LT;",
    "&Aopf;",
    "<a>",
    "</a>",
    "<p:a>",
    '<a b="',
    "<title>",
    "<title></item>",
    '<title a="',
    "<title><item>",
    "<item>",
    "<a xmlns:b='c' d='e'>",
    " ",
]


class TestLargeFeeds:
    """Reading a feed takes time in proportion to its size, whatever it holds."""

    # At most a few seconds for the largest feed on a small machine. Time that
    # grows with the square of the size would be hours.
    LIMIT_SECONDS = 90

    def read(self, middle):
        start = time.monotonic()
        root = parse_feed(
            f"<rss><channel>{ITEM.format(title='A & B', link='/a/')}{middle}</channel></rss>"
        )
        assert time.monotonic() - start < self.LIMIT_SECONDS
        return root

    @pytest.mark.parametrize("unit", REPEATED)
    def test_repeated_marker(self, unit):
        assert self.read(unit * (LARGEST // 16 // len(unit))) is not None

    @pytest.mark.parametrize("unit", ["<![CDATA[", "<"])
    def test_repeated_marker_at_the_size_limit(self, unit):
        assert self.read(unit * (LARGEST // len(unit))) is not None

    @pytest.mark.parametrize("unit", ["<b>", "&LT;", "<title>"])
    def test_large_title(self, unit):
        assert (
            self.read(ITEM.format(title=unit * (LARGEST // 4 // len(unit)), link="/b/")) is not None
        )

    def test_many_items(self):
        root = self.read(ITEM.format(title="Tom & <b> Jerry", link="/b/") * 50_000)
        assert len(root.findall(".//item")) == 50_001


class TestDeadPages:
    """A page that is gone fails alone; an unreachable or blocking site still pauses BIND."""

    def run(self, scraper, store, tmp_path):
        return run_job(str(tmp_path), scraper, store, TrackerManager(str(tmp_path)))

    @pytest.mark.parametrize("status", [404, 410])
    def test_dead_pages_at_the_top_do_not_hide_the_rest(
        self, site, scraper, fresh_store, tmp_path, status
    ):
        site.feed(list(range(1, 13)))
        site.books(list(range(4, 13)))
        for n in (1, 2, 3):
            site.pages[f"/book-{n}/"] = (status, "gone")
        outcome = self.run(scraper, fresh_store, tmp_path)
        assert (outcome.saved, outcome.failed) == (9, 3)
        assert outcome.partial
        assert scraper.circuit_breaker.is_open is False
        assert scraper.circuit_breaker.failures == 0

    @pytest.mark.parametrize("answer", [(403, "no"), (503, "down"), None])
    def test_blocked_or_unreachable_pages_still_open_the_breaker(
        self, site, scraper, fresh_store, tmp_path, answer
    ):
        site.feed(list(range(1, 13)))
        site.books(list(range(4, 13)))
        for n in (1, 2, 3):
            site.pages[f"/book-{n}/"] = answer
        outcome = self.run(scraper, fresh_store, tmp_path)
        assert outcome.saved == 0
        assert scraper.circuit_breaker.is_open is True
        assert site.count("/book-4/") == 0

    def test_a_dead_page_does_not_reset_the_count(self, site, scraper, fresh_store, tmp_path):
        site.feed([1, 2, 3, 4, 5])
        site.books([5])
        for n in (1, 3, 4):
            site.pages[f"/book-{n}/"] = (503, "down")
        self.run(scraper, fresh_store, tmp_path)
        assert scraper.circuit_breaker.is_open is True
        assert site.count("/book-5/") == 0

    def test_a_missing_feed_still_counts_against_the_site(self, site, scraper):
        with pytest.raises(FeedUnavailable) as caught:
            scraper.get_recent_books(raise_on_error=True)
        assert caught.value.reason == FeedUnavailable.UNAVAILABLE
        assert scraper.circuit_breaker.failures == 1

    def test_dead_pages_do_not_fail_a_quiet_run(self, site, scraper, fresh_store, tmp_path):
        site.feed([1, 2, 3])
        site.books([3])
        fresh_store.add_magnet(book_hash(3), "Book 3", "2026-12-01")
        outcome = self.run(scraper, fresh_store, tmp_path)
        assert (outcome.result, outcome.duplicates, outcome.failed) == ("empty", 1, 2)

    def test_a_dead_page_does_not_excuse_another_failure(
        self, site, scraper, fresh_store, tmp_path
    ):
        site.feed([1, 2, 3])
        site.books([3])
        site.pages["/book-2/"] = (200, "<html>no hash here</html>")
        fresh_store.add_magnet(book_hash(3), "Book 3", "2026-12-01")
        outcome = self.run(scraper, fresh_store, tmp_path)
        assert (outcome.result, outcome.failed) == ("failure", 2)

    def test_every_page_gone_is_a_failure(self, site, scraper, fresh_store, tmp_path):
        site.feed([1, 2, 3, 4])
        outcome = self.run(scraper, fresh_store, tmp_path)
        assert (outcome.result, outcome.failed, outcome.reason) == (
            "failure",
            4,
            "every page is gone",
        )

    @pytest.mark.parametrize(
        ("second", "gone"),
        [((404, "x"), True), (None, True), ((403, "x"), False), ((429, "x"), False)]
        + [((503, "x"), False), ((200, "Just a moment..."), False)],
    )
    def test_gone_needs_agreement_between_routes(self, site, scraper, monkeypatch, second, gone):
        """The first route says 404; ``second`` is what the last route gets."""
        site.pages["/second"] = second
        cloud = scraper.egress._fetch_cloudscraper
        monkeypatch.setattr(
            scraper.egress,
            "_fetch_cloudscraper",
            lambda url, proxy=None: cloud(f"{site.url}/second", proxy),
        )
        with pytest.raises(FetchExhausted) as caught:
            scraper.egress.fetch(f"{site.url}/missing")
        assert isinstance(caught.value, PageGone) is gone


class TestOddHash:
    """An entry whose page holds a hash BIND cannot read fails alone."""

    def run(self, site, scraper, store, tmp_path, value):
        site.feed([1, 2, 3, 4, 5])
        site.books([1, 3, 4, 5])
        site.pages["/book-2/"] = (
            200,
            f"<table><tr><td>Info Hash:</td><td>{value}</td></tr></table>",
        )
        return run_job(str(tmp_path), scraper, store, TrackerManager(str(tmp_path)))

    @pytest.mark.parametrize(
        "value", ["é" + "A" * 31, "A" * 31 + "Ａ", "1" * 32, "a" * 32 + "é", "٣" * 40, "\x00" * 32]
    )
    def test_it_counts_as_one_failed_entry(self, site, scraper, fresh_store, tmp_path, value):
        outcome = self.run(site, scraper, fresh_store, tmp_path, value)
        assert (outcome.saved, outcome.failed) == (4, 1)
        assert site.count("/book-5/") == 1

    def test_so_does_a_page_that_cannot_be_read_at_all(
        self, site, scraper, fresh_store, tmp_path, monkeypatch, caplog
    ):
        def fail(soup, url):
            if "book-2" in url:
                raise RecursionError("too deep")
            return None

        monkeypatch.setattr(scraper, "_parse_hash_table_th", fail)
        outcome = self.run(site, scraper, fresh_store, tmp_path, "none")
        assert (outcome.saved, outcome.failed) == (4, 1)
        assert "too deep" in caplog.text
