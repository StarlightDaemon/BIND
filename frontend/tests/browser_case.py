"""Run the built UI in a fresh browser context with no live HTTP server."""

import os
import unittest
from pathlib import Path
from urllib.parse import ParseResult, urlparse

from playwright.sync_api import Route, sync_playwright

DIST = Path(__file__).resolve().parents[2] / "src" / "static" / "dist"


class BrowserCase(unittest.TestCase):
    origin = "http://127.0.0.1:5050"

    @classmethod
    def setUpClass(cls):
        if not (DIST / "index.html").is_file():
            raise RuntimeError("Run npm run build in frontend before the browser tests.")
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(
            executable_path=os.getenv("BIND_TEST_CHROME") or None,
            args=["--disable-background-networking", "--no-proxy-server"],
        )
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        context = self.browser.new_context(service_workers="block")
        self.addCleanup(context.close)
        context.route("**/*", self._intercept)
        self.page = context.new_page()
        self.page.set_default_timeout(6000)
        self.browser_errors = []
        self.page.on("pageerror", lambda err: self.browser_errors.append(str(err)))

    def tearDown(self):
        self.assertEqual(self.browser_errors, [], "Uncaught browser errors")

    def goto(self, path: str):
        self.page.goto(self.origin + path)

    def _intercept(self, route: Route):
        request = route.request
        if not request.url.startswith(self.origin + "/"):
            return route.abort()
        url = urlparse(request.url)
        if url.path.startswith("/api/"):
            return self.api(route, url)
        if request.resource_type == "document":
            return route.fulfill(path=DIST / "index.html")
        if url.path.startswith("/static/dist/assets/"):
            asset = DIST / "assets" / Path(url.path).name
            if asset.is_file():
                return route.fulfill(path=asset)
        return route.abort()

    def api(self, route: Route, url: ParseResult):
        """Override only the endpoints used in the test scenario."""
        if url.path == "/api/me":
            return route.fulfill(
                json={
                    "authenticated": True,
                    "auth_enabled": True,
                    "username": "demo",
                    "totp_enabled": False,
                }
            )
        if url.path == "/api/setup/status":
            return route.fulfill(json={"setup_complete": True})
        if url.path == "/api/csrf-token":
            return route.fulfill(json={"csrf_token": "synthetic"})
        return route.abort()
