"""Browser regressions for F-D23-3: search, dashboard, metrics and log views.

Each test drives the built web UI with synthetic API answers. Answers can be
held back and delivered out of order, failed with HTTP 503 or dropped, so the
tests check that the page shows only what belongs to the latest request, says
plainly when loading failed and recovers through Retry.
"""

import hashlib
import re
import time
import unittest
from urllib.parse import parse_qs

from browser_case import BrowserCase
from playwright.sync_api import expect


def magnet(title):
    digest = hashlib.sha1(title.encode()).hexdigest()
    return {
        "info_hash": digest,
        "title": title,
        "hash": digest,
        "date": "2026-12-01",
        "magnet": f"magnet:?xt=urn:btih:{digest}",
        "collected_date": "2026-12-01",
    }


def magnet_list(query, titles):
    return {
        "magnets": [magnet(t) for t in titles],
        "query": query,
        "page": 1,
        "total_pages": 1,
        "total_count": len(titles),
    }


def log_data(log, *lines):
    lines = lines or (f"{log} line 2", f"{log} line 1")
    return {
        "logs": list(lines),
        "current_log": log,
        "log_file": f"{log}.log",
        "line_count": len(lines),
    }


def stats(enabled, tick=0):
    return {
        "system_status": "online",
        "status_message": "Daemon running",
        "magnet_count": 1,
        "recent_magnets": [magnet("Dashboard Book")],
        "server_time": f"2026-12-23 10:00:{tick:02d}",
        "scraping_enabled": enabled,
    }


METRICS = {
    "stats": {
        "total": 1234,
        "today": 3,
        "last_7_days": 20,
        "last_30_days": 90,
        "last_date": "2026-12-22",
    },
    "runs": [
        {
            "run_at": "2026-12-22T10:00:00",
            "result": "success",
            "new_items": 7,
            "failed_items": 0,
            "duration": 1.5,
        },
        {
            "run_at": "2026-12-22T09:00:00",
            "result": "partial",
            "new_items": 3,
            "failed_items": 8,
            "duration": 0.4,
        },
    ],
    "success_rate": 50,
    "daily_counts": [{"date": "2026-12-21", "count": 4}, {"date": "2026-12-22", "count": 3}],
    "now": "2026-12-23 10:00:00",
}

UNAVAILABLE = {"status": 503, "content_type": "text/plain", "body": "unavailable"}


def param(url, name):
    return parse_qs(url.query).get(name, [""])[0]


class ViewsCase(BrowserCase):
    """Answers API requests through the test's responder.

    A responder takes (route, url) and returns True when it handled the
    request; anything else goes to the shared stubs.
    """

    responder = None

    def api(self, route, url):
        if self.responder is not None and self.responder(route, url):
            return
        super().api(route, url)

    def wait_until(self, condition, what, timeout=5.0):
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"timed out waiting for {what}")
            self.page.wait_for_timeout(20)

    def settle(self):
        """Let the page handle what it has received and render it."""
        self.page.evaluate(
            "() => new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 50)))"
        )

    def deliver(self, route, **response):
        """Answer a held request and wait until the page has handled it."""
        request = route.request
        with self.page.expect_event("requestfinished", lambda r: r == request):
            route.fulfill(**response)
        self.settle()

    def search_box(self):
        return self.page.get_by_role("textbox", name="Search magnet titles")

    def downloads(self):
        return self.page.get_by_role("link", name="Download")


class MagnetsViewTest(ViewsCase):
    def test_late_answer_to_older_search_is_dropped(self):
        held = []

        def responder(route, url):
            if url.path != "/api/magnets":
                return False
            q = param(url, "q")
            if q:
                held.append((q, route))
            else:
                route.fulfill(json=magnet_list("", ["Initial Book"]))
            return True

        self.responder = responder
        self.goto("/magnets")
        expect(self.page.get_by_text("Initial Book")).to_be_visible()

        box = self.search_box()
        box.fill("older")
        box.press("Enter")
        self.wait_until(lambda: len(held) == 1, "the first search")
        # Rows and links for the previous search are gone while it loads.
        expect(self.page.get_by_text("Initial Book")).to_have_count(0)
        expect(self.downloads()).to_have_count(0)
        expect(self.page.get_by_text("No results")).to_have_count(0)

        box.fill("newer")
        box.press("Enter")
        self.wait_until(lambda: len(held) == 2, "the second search")
        (older_q, older), (newer_q, newer) = held
        self.assertEqual((older_q, newer_q), ("older", "newer"))

        self.deliver(newer, json=magnet_list("newer", ["Newer Book"]))
        expect(self.page.get_by_text("Newer Book")).to_be_visible()

        self.deliver(older, json=magnet_list("older", ["Older Book"]))
        expect(self.page.get_by_text("Older Book")).to_have_count(0)
        expect(self.page.get_by_text("Newer Book")).to_be_visible()
        expect(box).to_have_value("newer")
        expect(self.page).to_have_url(re.compile(r"/magnets\?q=newer$"))
        expect(self.downloads()).to_have_count(1)
        expect(self.downloads()).to_have_attribute("href", magnet("Newer Book")["magnet"])

    def test_back_and_forward_keep_search_box_and_results_together(self):
        def responder(route, url):
            if url.path != "/api/magnets":
                return False
            q = param(url, "q")
            route.fulfill(json=magnet_list(q, [f"{q.title()} Book"]))
            return True

        self.responder = responder
        self.goto("/magnets?q=alpha")
        box = self.search_box()
        expect(box).to_have_value("alpha")
        expect(self.page.get_by_text("Alpha Book")).to_be_visible()

        box.fill("beta")
        box.press("Enter")
        expect(self.page.get_by_text("Beta Book")).to_be_visible()
        expect(self.page).to_have_url(re.compile(r"/magnets\?q=beta$"))

        self.page.go_back()
        expect(self.page).to_have_url(re.compile(r"/magnets\?q=alpha$"))
        expect(box).to_have_value("alpha")
        expect(self.page.get_by_text("Alpha Book")).to_be_visible()
        expect(self.page.get_by_text("Beta Book")).to_have_count(0)
        expect(self.downloads()).to_have_attribute("href", magnet("Alpha Book")["magnet"])

        self.page.go_forward()
        expect(self.page).to_have_url(re.compile(r"/magnets\?q=beta$"))
        expect(box).to_have_value("beta")
        expect(self.page.get_by_text("Beta Book")).to_be_visible()
        expect(self.downloads()).to_have_attribute("href", magnet("Beta Book")["magnet"])

    def test_failed_search_shows_error_instead_of_old_rows_and_retries(self):
        attempts = []

        def responder(route, url):
            if url.path != "/api/magnets":
                return False
            q = param(url, "q")
            if q == "beta":
                attempts.append(route)
                if len(attempts) == 1:
                    route.fulfill(**UNAVAILABLE)
                    return True
            route.fulfill(json=magnet_list(q, [f"{q.title()} Book"]))
            return True

        self.responder = responder
        self.goto("/magnets?q=alpha")
        expect(self.page.get_by_text("Alpha Book")).to_be_visible()

        box = self.search_box()
        box.fill("beta")
        box.press("Enter")
        alert = self.page.get_by_role("alert").filter(has_text="Could not load the magnet list")
        expect(alert).to_be_visible()
        expect(alert).to_contain_text("503")
        expect(box).to_have_value("beta")
        expect(self.page.get_by_text("Alpha Book")).to_have_count(0)
        expect(self.downloads()).to_have_count(0)
        expect(self.page.get_by_text("No results")).to_have_count(0)
        expect(self.page.get_by_text("No magnets indexed yet.")).to_have_count(0)

        self.page.get_by_role("button", name="Retry").click()
        expect(self.page.get_by_text("Beta Book")).to_be_visible()
        expect(alert).to_have_count(0)
        expect(self.downloads()).to_have_attribute("href", magnet("Beta Book")["magnet"])
        self.assertEqual(len(attempts), 2)


class LogsViewTest(ViewsCase):
    def test_failed_tab_hides_previous_log_and_retries(self):
        daemon_calls = []

        def responder(route, url):
            if url.path != "/api/logs":
                return False
            log = param(url, "log")
            if log == "daemon":
                daemon_calls.append(route)
                if len(daemon_calls) == 1:
                    route.fulfill(**UNAVAILABLE)
                    return True
            route.fulfill(json=log_data(log))
            return True

        self.responder = responder
        self.goto("/logs")
        security = self.page.get_by_role("tab", name="Security Log")
        daemon = self.page.get_by_role("tab", name="Daemon Log")
        expect(security).to_have_attribute("aria-selected", "true")
        expect(daemon).to_have_attribute("aria-selected", "false")
        expect(self.page.get_by_text("security line 1")).to_be_visible()
        expect(self.page.get_by_text("security.log")).to_be_visible()

        daemon.click()
        expect(daemon).to_have_attribute("aria-selected", "true")
        expect(security).to_have_attribute("aria-selected", "false")
        expect(self.page.get_by_role("tabpanel", name="Daemon Log")).to_be_visible()
        alert = self.page.get_by_role("alert").filter(has_text="Could not load the daemon log")
        expect(alert).to_be_visible()
        expect(self.page.get_by_text("security line 1")).to_have_count(0)
        expect(self.page.get_by_text("security.log")).to_have_count(0)
        expect(self.page.get_by_text("No log entries found.")).to_have_count(0)

        self.page.get_by_role("button", name="Retry").click()
        expect(self.page.get_by_text("daemon line 1")).to_be_visible()
        expect(self.page.get_by_text("daemon.log")).to_be_visible()
        expect(alert).to_have_count(0)
        self.assertEqual(len(daemon_calls), 2)

    def test_late_answer_for_other_tab_is_dropped_and_arrow_keys_switch_tabs(self):
        hold = {"on": False}
        held = []

        def responder(route, url):
            if url.path != "/api/logs":
                return False
            log = param(url, "log")
            if hold["on"]:
                held.append((log, route))
            else:
                route.fulfill(json=log_data(log))
            return True

        self.responder = responder
        self.goto("/logs")
        security = self.page.get_by_role("tab", name="Security Log")
        daemon = self.page.get_by_role("tab", name="Daemon Log")
        expect(self.page.get_by_text("security line 1")).to_be_visible()

        hold["on"] = True
        security.focus()
        security.press("ArrowRight")
        expect(daemon).to_be_focused()
        expect(daemon).to_have_attribute("aria-selected", "true")
        self.wait_until(lambda: len(held) == 1, "the daemon log request")

        daemon.press("ArrowLeft")
        expect(security).to_be_focused()
        expect(security).to_have_attribute("aria-selected", "true")
        self.wait_until(lambda: len(held) == 2, "the security log request")
        (first_log, first), (second_log, second) = held
        self.assertEqual((first_log, second_log), ("daemon", "security"))

        self.deliver(second, json=log_data("security", "security line 3"))
        expect(self.page.get_by_text("security line 3")).to_be_visible()

        self.deliver(first, json=log_data("daemon"))
        expect(security).to_have_attribute("aria-selected", "true")
        expect(self.page.get_by_text("security line 3")).to_be_visible()
        expect(self.page.get_by_text("security.log")).to_be_visible()
        expect(self.page.get_by_text("daemon line 1")).to_have_count(0)
        expect(self.page.get_by_text("daemon.log")).to_have_count(0)


class MetricsViewTest(ViewsCase):
    def test_failure_is_not_reported_as_no_runs_and_retry_recovers(self):
        calls = []

        def responder(route, url):
            if url.path != "/api/metrics":
                return False
            calls.append(route)
            if len(calls) == 1:
                route.fulfill(**UNAVAILABLE)
            else:
                route.fulfill(json=METRICS)
            return True

        self.responder = responder
        self.goto("/metrics")
        alert = self.page.get_by_role("alert").filter(has_text="Could not load the metrics")
        expect(alert).to_be_visible()
        expect(alert).to_contain_text("503")
        expect(self.page.get_by_text("No scrape runs recorded yet.")).to_have_count(0)
        expect(self.page.get_by_text("No runs recorded")).to_have_count(0)

        self.page.get_by_role("button", name="Retry").click()
        expect(self.page.get_by_text("50% success over last 2 runs")).to_be_visible()
        expect(self.page.get_by_text("1234", exact=True)).to_be_visible()
        partial = self.page.get_by_role("row").filter(has_text="partial")
        expect(partial.get_by_text("8", exact=True)).to_be_visible()
        expect(partial.get_by_text("3", exact=True)).to_be_visible()
        expect(self.page.get_by_text("Last updated: 2026-12-23 10:00:00")).to_be_visible()
        expect(alert).to_have_count(0)
        self.assertEqual(len(calls), 2)


class DashboardViewTest(ViewsCase):
    def test_failed_first_load_is_not_an_empty_index_and_retry_recovers(self):
        calls = []

        def responder(route, url):
            if url.path != "/api/stats":
                return False
            calls.append(route)
            if len(calls) == 1:
                route.abort()
            else:
                route.fulfill(json=stats(True, len(calls)))
            return True

        self.responder = responder
        self.goto("/")
        alert = self.page.get_by_role("alert").filter(has_text="Could not load the dashboard")
        expect(alert).to_be_visible()
        expect(alert).to_contain_text("Check the connection")
        expect(self.page.get_by_text("No magnets indexed yet.")).to_have_count(0)

        self.page.get_by_role("button", name="Retry").click()
        expect(self.page.get_by_text("Dashboard Book")).to_be_visible()
        expect(self.downloads()).to_have_attribute("href", magnet("Dashboard Book")["magnet"])
        expect(alert).to_have_count(0)

    def test_refresh_sent_before_enabling_cannot_undo_it(self):
        if not hasattr(self.page, "clock"):
            self.skipTest("this Playwright version cannot control the page clock")
        state = {"enabled": False, "hold_polls": False, "tick": 0}
        held_polls = []
        manual_after_enable = []

        def responder(route, url):
            if url.path == "/api/scraping/enable":
                state["enabled"] = True
                route.fulfill(json={"ok": True, "message": "Scraping enabled."})
                return True
            if url.path != "/api/stats":
                return False
            background = route.request.headers.get("x-bind-background") == "1"
            if background and state["hold_polls"]:
                held_polls.append(route)
                return True
            if not background and state["enabled"]:
                manual_after_enable.append(route)
            state["tick"] += 1
            route.fulfill(json=stats(state["enabled"], state["tick"]))
            return True

        self.responder = responder
        self.page.clock.install()
        self.goto("/")
        paused = self.page.get_by_text("Archiving is paused")
        expect(paused).to_be_visible()

        state["hold_polls"] = True
        self.page.clock.fast_forward(10_000)
        self.wait_until(lambda: held_polls, "a timed refresh")

        self.page.get_by_role("button", name="Begin Archiving").click()
        expect(paused).to_have_count(0)
        self.wait_until(lambda: manual_after_enable, "the refresh after enabling")

        # The refresh sent before the change still says paused and arrives last.
        self.deliver(held_polls[0], json=stats(False, 59))
        expect(paused).to_have_count(0)
        self.assertEqual(len(held_polls), 1)


if __name__ == "__main__":
    unittest.main()
