"""Faults of the source site, read through the real fetching code (tests/source_site.py)."""

import pytest
from src.core.egress_manager import EgressManager
from src.core.scraper import BindScraper, FeedUnavailable
from tests.source_site import source_site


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
