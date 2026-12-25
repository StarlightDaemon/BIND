"""Browser regressions for the December 23 settings and account findings.

F-D23-2: settings saves (trackers included) stay blocked until the settings
have loaded, a failed load can be retried, and clearing saved trackers needs
a deliberate confirmation.
F-D23-11: settings inputs have labels and help text, notifications keep the
theme in both colour schemes, and the navigation rail is usable by name and
keyboard.
F-D23-12: an interrupted check after a successful sign-in can be retried,
a password change with sign-in off is confirmed on the page, an
interrupted two-step enrollment leads to replacing the unseen backup codes,
a refused (reused) code gets guidance, and an interrupted account setup
leads to the sign-in page.

All responses are synthetic and served by the test.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from urllib.parse import ParseResult

from browser_case import BrowserCase
from playwright.sync_api import Route, expect

PASSWORD = "violet harbor lantern"
TRACKERS = "udp://tracker.example.test:1337/announce\nudp://tracker2.example.test:6969/announce"

CONFIG = {
    "ABB_URL": "http://scrape-target.example.test",
    "SCRAPE_INTERVAL": "60",
    "BIND_PROXY": "",
    "BASE_URL": "",
    "CIRCUIT_BREAKER_THRESHOLD": "3",
    "CIRCUIT_BREAKER_COOLDOWN": "300",
    "BIND_PROXIES": "",
    "BIND_JOB_TIMEOUT": "3600",
    "BIND_IP_FILTER": "true",
    "BIND_AUTH_ENABLED": "true",
    "SCRAPING_ENABLED": "false",
}

TRANSPARENT = "rgba(0, 0, 0, 0)"

Handler = Callable[[Route], None]


def settings_body(**config: str) -> dict[str, Any]:
    return {"config": {**CONFIG, **config}, "pinned": [], "trackers_text": TRACKERS}


def me_body(
    *, authenticated: bool, auth_enabled: bool = True, totp: bool = False
) -> dict[str, Any]:
    return {
        "authenticated": authenticated,
        "auth_enabled": auth_enabled,
        "username": "demo" if authenticated and auth_enabled else None,
        "totp_enabled": totp,
        "idle_minutes": 30,
    }


class Forms23Case(BrowserCase):
    """Serves the handlers a test registers with serve(); records each call."""

    def serve(self, handlers: dict[tuple[str, str], Handler]) -> None:
        self.handlers = {
            ("GET", "/api/2fa/status"): lambda r: r.fulfill(
                json={"enabled": False, "backup_codes_left": 0}
            ),
            **handlers,
        }
        self.calls: list[tuple[str, str, Any]] = []

    def api(self, route: Route, url: ParseResult) -> None:
        method = route.request.method
        handler = getattr(self, "handlers", {}).get((method, url.path))
        if handler is None:
            super().api(route, url)
            return
        body = route.request.post_data_json if method == "POST" else None
        self.calls.append((method, url.path, body))
        handler(route)

    def posts(self, path: str) -> list[Any]:
        return [body for method, p, body in self.calls if method == "POST" and p == path]

    def gets(self, path: str) -> int:
        return sum(1 for method, p, _ in self.calls if method == "GET" and p == path)

    def is_disabled(self, locator: Any) -> bool:
        # :disabled also covers controls inside a disabled fieldset.
        return bool(locator.evaluate("el => el.matches(':disabled')"))

    def ok(self, message: str) -> Handler:
        return lambda r: r.fulfill(json={"ok": True, "message": message})


# ── F-D23-2: no saves from unloaded settings ─────────────────────────────────


class SettingsLoadTests(Forms23Case):
    def test_network_tab_says_what_the_proxy_does_not_do(self) -> None:
        self.serve({("GET", "/api/settings"): lambda r: r.fulfill(json=settings_body())})
        self.goto("/settings")
        self.page.get_by_role("tab", name="Network").click()
        note = "uses this proxy only if that fails. It does not hide your address."
        expect(self.page.get_by_text(note)).to_be_visible()

    def test_unusable_proxy_is_named_until_it_is_corrected(self) -> None:
        problem = "BIND_PROXY (in config.env) is not a valid proxy URL."
        body = settings_body(BIND_PROXY="ftp://p.example.test") | {"proxy_problem": problem}
        saved = {
            "ok": True,
            "message": "Saved.",
            "proxy_problem": None,
            "masked_proxies": {"BIND_PROXY": "http://p.example.test"},
        }
        self.serve(
            {
                ("GET", "/api/settings"): lambda r: r.fulfill(json=body),
                ("POST", "/api/settings"): lambda r: r.fulfill(json=saved),
            }
        )
        page = self.page
        self.goto("/settings")
        expect(page.get_by_text(problem)).to_be_visible()
        page.get_by_role("tab", name="Network").click()
        page.get_by_label("Proxy (optional)").fill("http://p.example.test")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_text(problem)).to_have_count(0)

    def test_failed_load_blocks_every_save_until_retry_succeeds(self) -> None:
        loads = iter([503, 200])

        def settings_get(route: Route) -> None:
            if next(loads) == 503:
                route.fulfill(status=503, json={"ok": False, "message": "Line 2 is damaged."})
            else:
                route.fulfill(json=settings_body())

        self.serve(
            {
                ("GET", "/api/settings"): settings_get,
                ("POST", "/api/settings"): self.ok("Settings saved."),
                ("POST", "/api/settings/trackers"): self.ok("Trackers updated successfully."),
            }
        )
        page = self.page
        self.goto("/settings")

        alert = page.get_by_role("alert").filter(has_text="Settings could not be loaded")
        expect(alert).to_be_visible()
        # The server's reason, not a guess about the connection.
        expect(alert).to_contain_text("Line 2 is damaged.")

        save = page.get_by_role("button", name="Save", exact=True)
        self.assertTrue(self.is_disabled(save))
        save.click(force=True)

        page.get_by_role("tab", name="Trackers").click()
        update = page.get_by_role("button", name="Update Trackers")
        trackers = page.get_by_label("Magnet Trackers", exact=True)
        self.assertTrue(self.is_disabled(update))
        self.assertTrue(self.is_disabled(trackers))
        expect(trackers).to_have_value("")
        update.click(force=True)

        # Nothing was written while the settings were unknown.
        self.assertEqual(self.posts("/api/settings/trackers"), [])
        self.assertEqual(self.posts("/api/settings"), [])

        alert.get_by_role("button", name="Retry").click()
        expect(trackers).to_have_value(TRACKERS)
        expect(alert).to_have_count(0)
        self.assertFalse(self.is_disabled(update))
        self.assertEqual(self.gets("/api/settings"), 2)

        update.click()
        expect(page.get_by_text("Trackers updated successfully.")).to_be_visible()
        self.assertEqual(self.posts("/api/settings/trackers"), [{"trackers": TRACKERS}])

        page.get_by_role("tab", name="Scraping").click()
        expect(page.get_by_label("Target URL", exact=True)).to_have_value(CONFIG["ABB_URL"])
        interval = page.get_by_label("Scraping Interval (minutes)", exact=True)
        expect(interval).to_have_value(CONFIG["SCRAPE_INTERVAL"])
        interval.fill("90")
        save.click()
        expect(page.get_by_text("Settings saved.")).to_be_visible()
        # Another tab may have changed the other fields since this load.
        self.assertEqual(self.posts("/api/settings"), [{"SCRAPE_INTERVAL": "90"}])
        save.click()
        expect(page.get_by_text("No changes to save.")).to_be_visible()
        self.assertEqual(len(self.posts("/api/settings")), 1)
        interval.fill("60")
        with page.expect_response("**/api/settings"):
            save.click()
        self.assertEqual(self.posts("/api/settings")[-1], {"SCRAPE_INTERVAL": "60"})

    def test_pending_load_blocks_saves_and_then_fills_the_form(self) -> None:
        held: list[Route] = []
        self.serve(
            {
                ("GET", "/api/settings"): held.append,
                ("POST", "/api/settings/trackers"): self.ok("Trackers updated successfully."),
            }
        )
        page = self.page
        self.goto("/settings")

        expect(page.get_by_text("Loading settings…")).to_be_visible()
        page.get_by_role("tab", name="Trackers").click()
        update = page.get_by_role("button", name="Update Trackers")
        self.assertTrue(self.is_disabled(update))
        update.click(force=True)
        self.assertEqual(self.posts("/api/settings/trackers"), [])
        self.assertEqual(len(held), 1)

        held[0].fulfill(json=settings_body())
        trackers = page.get_by_label("Magnet Trackers", exact=True)
        expect(trackers).to_have_value(TRACKERS)
        expect(page.get_by_text("Loading settings…")).to_have_count(0)
        self.assertFalse(self.is_disabled(update))

    def test_clearing_saved_trackers_needs_confirmation(self) -> None:
        saves = {"count": 0}

        def save_trackers(route: Route) -> None:
            saves["count"] += 1
            route.fulfill(json={"ok": True, "message": f"Trackers updated ({saves['count']})."})

        self.serve(
            {
                ("GET", "/api/settings"): lambda r: r.fulfill(json=settings_body()),
                ("POST", "/api/settings/trackers"): save_trackers,
            }
        )
        page = self.page
        self.goto("/settings")
        page.get_by_role("tab", name="Trackers").click()
        trackers = page.get_by_label("Magnet Trackers", exact=True)
        expect(trackers).to_have_value(TRACKERS)

        trackers.fill("  \n")
        page.get_by_role("button", name="Update Trackers").click()
        dialog = page.get_by_role("dialog", name="Remove every tracker?")
        expect(dialog).to_be_visible()
        self.assertEqual(self.posts("/api/settings/trackers"), [])

        # Cancelling keeps the draft and writes nothing.
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_have_count(0)
        expect(trackers).to_have_value("  \n")
        self.assertEqual(self.posts("/api/settings/trackers"), [])

        page.get_by_role("button", name="Update Trackers").click()
        dialog.get_by_role("button", name="Remove all trackers").click()
        expect(dialog).to_have_count(0)
        expect(page.get_by_text("Trackers updated (1).")).to_be_visible()
        self.assertEqual(self.posts("/api/settings/trackers"), [{"trackers": ""}])

        # Once the saved list is empty, saving an empty list again asks nothing.
        page.get_by_role("button", name="Update Trackers").click()
        expect(page.get_by_text("Trackers updated (2).")).to_be_visible()
        expect(dialog).to_have_count(0)
        self.assertEqual(len(self.posts("/api/settings/trackers")), 2)

    def test_failed_tracker_save_keeps_the_draft(self) -> None:
        self.serve(
            {
                ("GET", "/api/settings"): lambda r: r.fulfill(json=settings_body()),
                ("POST", "/api/settings/trackers"): lambda r: r.fulfill(
                    status=503, json={"ok": False, "message": "Could not save trackers."}
                ),
            }
        )
        page = self.page
        self.goto("/settings")
        page.get_by_role("tab", name="Trackers").click()
        trackers = page.get_by_label("Magnet Trackers", exact=True)
        expect(trackers).to_have_value(TRACKERS)
        draft = "udp://draft.example.test:1/announce"
        trackers.fill(draft)
        page.get_by_role("button", name="Update Trackers").click()
        expect(page.get_by_text("Could not save trackers.")).to_be_visible()
        expect(trackers).to_have_value(draft)
        self.assertEqual(self.posts("/api/settings/trackers"), [{"trackers": draft}])


# ── F-D23-11: labels, themed notifications, rail ─────────────────────────────


class SettingsPresentationTests(Forms23Case):
    FIELDS = {
        "Target URL": "AudioBookBay domain",
        "Scraping Interval (minutes)": "15–1440",
        "RSS Base URL Override (optional)": "Override auto-detected",
        "Job Timeout (seconds)": "60–86400",
        "Proxy (optional)": "HTTP/SOCKS5",
        "Proxy List (optional)": "Comma-separated",
        "Circuit Breaker — Failure Threshold": "Failures before cooldown",
        "Circuit Breaker — Cooldown (seconds)": "Wait time after failures",
        "Magnet Trackers": "One tracker URL per line",
        "New Password": "12 to 256 characters",
    }

    DESCRIBE = """el => ({
        labels: el.labels ? el.labels.length : 0,
        description: (el.getAttribute('aria-describedby') || '').split(/\\s+/)
            .filter(Boolean)
            .map((id) => (document.getElementById(id) || {}).textContent || '')
            .join(' '),
    })"""

    def test_settings_inputs_have_labels_and_help(self) -> None:
        self.serve({("GET", "/api/settings"): lambda r: r.fulfill(json=settings_body())})
        page = self.page
        self.goto("/settings")
        expect(page.get_by_label("Target URL", exact=True)).to_have_value(CONFIG["ABB_URL"])

        for label, helper in self.FIELDS.items():
            with self.subTest(label=label):
                field = page.get_by_label(label, exact=True)
                expect(field).to_have_count(1)
                info = field.evaluate(self.DESCRIBE)
                self.assertEqual(info["labels"], 1)
                self.assertIn(helper, info["description"])

        for label in ("Current Password", "Confirm New Password"):
            with self.subTest(label=label):
                expect(page.get_by_label(label, exact=True)).to_have_count(1)

    def _toast_style(self, scheme: str) -> dict[str, str]:
        self.page.add_init_script(
            f"window.localStorage.setItem('mantine-color-scheme-value', '{scheme}');"
        )
        self.serve(
            {
                ("GET", "/api/settings"): lambda r: r.fulfill(json=settings_body()),
                ("POST", "/api/settings/trackers"): self.ok("Trackers updated successfully."),
            }
        )
        page = self.page
        self.goto("/settings")
        expect(page.locator("html")).to_have_attribute("data-mantine-color-scheme", scheme)
        page.get_by_role("tab", name="Trackers").click()
        expect(page.get_by_label("Magnet Trackers", exact=True)).to_have_value(TRACKERS)
        page.get_by_role("button", name="Update Trackers").click()

        message = page.get_by_text("Trackers updated successfully.")
        expect(message).to_be_visible()
        # The notification's own box: the message paragraph's parent.
        box = message.locator("xpath=..")
        expect(box).to_have_css("opacity", "1")
        style: dict[str, str] = box.evaluate(
            """el => {
                const s = getComputedStyle(el);
                return {
                    background: s.backgroundColor,
                    stripeWidth: s.borderLeftWidth,
                    stripeColor: s.borderLeftColor,
                    surfaceVar: s.getPropertyValue('--fujin-bg-surface').trim(),
                };
            }"""
        )
        self.assertNotEqual(style["background"], TRANSPARENT)
        self.assertEqual(style["stripeWidth"], "4px")
        self.assertNotIn(style["stripeColor"], (TRANSPARENT, ""))
        self.assertNotEqual(style["surfaceVar"], "")
        return style

    def test_notification_is_themed_in_light_scheme(self) -> None:
        style = self._toast_style("light")
        self.assertEqual(style["background"], "rgb(255, 255, 255)")

    def test_notification_is_themed_in_dark_scheme(self) -> None:
        style = self._toast_style("dark")
        self.assertNotEqual(style["background"], "rgb(255, 255, 255)")

    def test_rail_is_named_and_works_from_the_keyboard(self) -> None:
        self.serve({("GET", "/api/settings"): lambda r: r.fulfill(json=settings_body())})
        page = self.page
        self.goto("/settings")
        nav = page.get_by_role("navigation", name="Main")
        expect(nav.get_by_role("button", name="Settings")).to_have_attribute("aria-current", "page")

        toggle = page.get_by_role("button", name="Collapse menu")
        expect(toggle).to_have_attribute("aria-expanded", "true")
        toggle.focus()
        page.keyboard.press("Enter")
        expanded = page.get_by_role("button", name="Expand menu")
        expect(expanded).to_have_attribute("aria-expanded", "false")

        # Collapsed, the icon-only buttons still carry their names.
        for name in ("Dashboard", "Magnets", "Metrics", "Settings", "System Logs"):
            with self.subTest(name=name):
                expect(nav.get_by_role("button", name=name, exact=True)).to_have_count(1)
        expect(nav.get_by_role("button", name="Settings")).to_have_attribute("aria-current", "page")

        nav.get_by_role("button", name="Metrics").focus()
        page.keyboard.press("Enter")
        expect(page).to_have_url(re.compile(r"/metrics$"))


# ── F-D23-12: account changes that were interrupted or not confirmed ─────────


class AccountFlowTests(Forms23Case):
    def test_interrupted_session_check_after_sign_in_offers_retry(self) -> None:
        state = {"signed_in": False, "me_failures": 0}

        def me(route: Route) -> None:
            if state["me_failures"]:
                state["me_failures"] -= 1
                route.fulfill(status=503, json={"ok": False, "message": "Unavailable"})
                return
            route.fulfill(json=me_body(authenticated=state["signed_in"]))

        def login(route: Route) -> None:
            state["signed_in"] = True
            state["me_failures"] = 1
            route.fulfill(json={"ok": True})

        self.serve({("GET", "/api/me"): me, ("POST", "/api/login"): login})
        page = self.page
        self.goto("/login")
        page.get_by_label("User name").fill("demo")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Sign In").click()

        expect(page.get_by_text("BIND accepted your sign-in")).to_be_visible()
        expect(page.get_by_label("Password", exact=True)).to_have_count(0)
        expect(page).to_have_url(re.compile(r"/login$"))

        page.get_by_role("button", name="Try again").click()
        expect(page).to_have_url(re.compile(r"/$"))
        expect(page.get_by_role("navigation", name="Main")).to_be_visible()
        # The password was sent once; the retry only checked the session.
        self.assertEqual(len(self.posts("/api/login")), 1)

    def test_repeated_session_check_failure_keeps_retry(self) -> None:
        state = {"signed_in": False, "me_failures": 0}

        def me(route: Route) -> None:
            if state["me_failures"]:
                state["me_failures"] -= 1
                route.abort()
                return
            route.fulfill(json=me_body(authenticated=state["signed_in"]))

        def login(route: Route) -> None:
            state["signed_in"] = True
            state["me_failures"] = 2
            route.fulfill(json={"ok": True})

        self.serve({("GET", "/api/me"): me, ("POST", "/api/login"): login})
        page = self.page
        self.goto("/login")
        page.get_by_label("User name").fill("demo")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Sign In").click()
        retry = page.get_by_role("button", name="Try again")
        expect(retry).to_be_visible()

        retry.click()
        expect(page.get_by_role("alert")).to_contain_text("still did not answer")
        expect(retry).to_be_visible()

        retry.click()
        expect(page).to_have_url(re.compile(r"/$"))
        self.assertEqual(len(self.posts("/api/login")), 1)

    def test_refused_code_stays_refused_and_explains_single_use(self) -> None:
        state = {"signed_in": False}
        wrong = "The code is wrong. Check that your phone's clock is right and try again."

        def code(route: Route) -> None:
            if route.request.post_data_json.get("code") == "111111":
                route.fulfill(status=401, json={"ok": False, "error": wrong, "message": wrong})
                return
            state["signed_in"] = True
            route.fulfill(json={"ok": True})

        self.serve(
            {
                ("GET", "/api/me"): lambda r: r.fulfill(
                    json=me_body(authenticated=state["signed_in"], totp=True)
                ),
                ("POST", "/api/login"): lambda r: r.fulfill(
                    json={"ok": True, "two_factor_required": True}
                ),
                ("POST", "/api/login/2fa"): code,
            }
        )
        page = self.page
        self.goto("/login")
        page.get_by_label("User name").fill("demo")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Sign In").click()

        field = page.get_by_label("Code", exact=True)
        field.fill("111111")
        page.get_by_role("button", name="Sign In").click()
        expect(page.get_by_role("alert")).to_contain_text("The code is wrong")
        expect(page.get_by_text("Each code works only once")).to_be_visible()
        expect(page).to_have_url(re.compile(r"/login$"))
        expect(field).to_have_value("")

        field.fill("222222")
        page.get_by_role("button", name="Sign In").click()
        expect(page).to_have_url(re.compile(r"/$"))
        self.assertEqual([b["code"] for b in self.posts("/api/login/2fa")], ["111111", "222222"])

    def test_password_change_with_sign_in_off_is_confirmed(self) -> None:
        self.serve(
            {
                ("GET", "/api/me"): lambda r: r.fulfill(
                    json=me_body(authenticated=True, auth_enabled=False)
                ),
                ("GET", "/api/settings"): lambda r: r.fulfill(
                    json=settings_body(BIND_AUTH_ENABLED="false")
                ),
                ("POST", "/api/settings/password"): self.ok("Password changed."),
            }
        )
        page = self.page
        self.goto("/settings")
        page.get_by_role("tab", name="Access & Security").click()
        new_password = "quiet meadow compass"
        page.get_by_label("Current Password", exact=True).fill(PASSWORD)
        page.get_by_label("New Password", exact=True).fill(new_password)
        page.get_by_label("Confirm New Password", exact=True).fill(new_password)
        page.get_by_role("button", name="Change Password").click()

        notice = page.get_by_role("status").filter(
            has_text="Password changed. Sign-in is turned off"
        )
        expect(notice).to_be_visible()
        expect(page.get_by_label("Current Password", exact=True)).to_have_value("")
        expect(page).to_have_url(re.compile(r"/settings$"))
        self.assertEqual(
            self.posts("/api/settings/password"),
            [
                {
                    "current_password": PASSWORD,
                    "new_password": new_password,
                    "confirm_new_password": new_password,
                }
            ],
        )

    def test_interrupted_two_step_enrollment_leads_to_new_backup_codes(self) -> None:
        state = {"totp": False}
        secret = "JBSWY3DPEHPK3PXP"
        codes = [f"code{n:02d}-test{n:02d}" for n in range(10)]

        def enable(route: Route) -> None:
            # The server turned it on, but the reply never arrived.
            state["totp"] = True
            route.abort()

        def new_codes(route: Route) -> None:
            if route.request.post_data_json.get("code") == "123456":
                route.fulfill(
                    status=403,
                    json={
                        "ok": False,
                        "reauth_required": True,
                        "totp_required": True,
                        "message": "Wrong code. Nothing was saved.",
                    },
                )
                return
            route.fulfill(json={"ok": True, "backup_codes": codes, "message": "New backup codes."})

        self.serve(
            {
                ("GET", "/api/me"): lambda r: r.fulfill(
                    json=me_body(authenticated=True, totp=state["totp"])
                ),
                ("GET", "/api/settings"): lambda r: r.fulfill(json=settings_body()),
                ("GET", "/api/2fa/status"): lambda r: r.fulfill(
                    json={"enabled": state["totp"], "backup_codes_left": 10 if state["totp"] else 0}
                ),
                ("POST", "/api/2fa/setup"): lambda r: r.fulfill(
                    json={
                        "ok": True,
                        "secret": secret,
                        "otpauth_uri": f"otpauth://totp/BIND:demo?secret={secret}&issuer=BIND",
                    }
                ),
                ("POST", "/api/2fa/enable"): enable,
                ("POST", "/api/2fa/backup-codes"): new_codes,
            }
        )
        page = self.page
        self.goto("/settings")
        page.get_by_role("tab", name="Access & Security").click()
        page.get_by_role("button", name="Set up two-step sign-in").click()
        setup_dialog = page.get_by_role("dialog", name="Set up two-step sign-in")
        setup_dialog.get_by_label("Your password").fill(PASSWORD)
        setup_dialog.get_by_role("button", name="Continue").click()

        expect(page.get_by_text("delete that entry")).to_be_visible()
        page.locator("#totp-setup-code").fill("123456")
        page.get_by_role("button", name="Turn on two-step sign-in").click()

        missed = page.get_by_role("alert").filter(has_text="did not reach this page")
        expect(missed).to_be_visible()
        expect(missed).to_contain_text("wait for the app to show the next one")
        expect(page.locator("#totp-setup-code")).to_have_count(0)
        self.assertEqual(len(self.posts("/api/2fa/enable")), 1)

        page.get_by_role("button", name="Get new backup codes").click()
        dialog = page.get_by_role("dialog", name="Get new backup codes")
        expect(dialog).to_contain_text("Each code works only once")
        dialog.get_by_label("Your password").fill(PASSWORD)
        dialog.locator("#reauth-code").fill("123456")
        dialog.get_by_role("button", name="Get new codes").click()
        expect(dialog.get_by_role("alert")).to_contain_text("Wrong code. Nothing was saved.")

        dialog.get_by_label("Your password").fill(PASSWORD)
        dialog.locator("#reauth-code").fill("654321")
        dialog.get_by_role("button", name="Get new codes").click()
        expect(page.get_by_role("heading", name="Your backup codes")).to_be_visible()
        expect(page.get_by_text(codes[0], exact=True)).to_be_visible()
        expect(missed).to_have_count(0)
        self.assertEqual(
            [b["code"] for b in self.posts("/api/2fa/backup-codes")], ["123456", "654321"]
        )
        self.assertEqual(len(self.posts("/api/2fa/enable")), 1)

    def test_interrupted_account_setup_leads_to_sign_in(self) -> None:
        state = {"created": False}

        def create(route: Route) -> None:
            # The account was saved, but the reply never arrived.
            state["created"] = True
            route.abort()

        self.serve(
            {
                ("GET", "/api/me"): lambda r: r.fulfill(json=me_body(authenticated=False)),
                ("GET", "/api/setup/status"): lambda r: r.fulfill(
                    json={"setup_complete": state["created"]}
                ),
                ("POST", "/api/setup"): create,
            }
        )
        page = self.page
        self.goto("/setup")
        page.get_by_label("Setup code").fill("abcd-efgh-jkmn")
        page.get_by_label("Username").fill("owner_1")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_label("Confirm Password").fill(PASSWORD)
        page.get_by_role("button", name="Create Account").click()

        expect(page).to_have_url(re.compile(r"/login$"))
        expect(page.get_by_text("An account already exists")).to_be_visible()
        expect(page.get_by_text("python -m src.admin reset-password")).to_be_visible()
        self.assertEqual([b["setup_code"] for b in self.posts("/api/setup")], ["abcd-efgh-jkmn"])

    def test_sign_in_turned_off_does_not_force_setup(self) -> None:
        for auth_enabled, expected in ((False, r"/logs$"), (True, r"/setup$")):
            with self.subTest(auth_enabled=auth_enabled):
                body = me_body(authenticated=not auth_enabled) | {"auth_enabled": auth_enabled}
                self.serve(
                    {
                        ("GET", "/api/me"): lambda r, b=body: r.fulfill(json=b),
                        ("GET", "/api/setup/status"): lambda r: r.fulfill(
                            json={"setup_complete": False}
                        ),
                    }
                )
                self.goto("/logs")
                expect(self.page.get_by_role("button").first).to_be_visible()
                expect(self.page).to_have_url(re.compile(expected))

    def test_wrong_setup_code_shows_the_reason_and_keeps_the_form(self) -> None:
        reason = "The setup code is wrong."
        self.serve(
            {
                ("GET", "/api/me"): lambda r: r.fulfill(json=me_body(authenticated=False)),
                ("GET", "/api/setup/status"): lambda r: r.fulfill(json={"setup_complete": False}),
                ("POST", "/api/setup"): lambda r: r.fulfill(status=403, json={"error": reason}),
            }
        )
        page = self.page
        self.goto("/setup")
        expect(page.get_by_text("docker logs bind")).to_be_visible()
        page.get_by_label("Setup code").fill("abcd-efgh-jkmn")
        page.get_by_label("Username").fill("owner_1")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_label("Confirm Password").fill(PASSWORD)
        page.get_by_role("button", name="Create Account").click()
        expect(page.get_by_text(reason)).to_be_visible()
        expect(page.get_by_label("Username")).to_have_value("owner_1")

    def test_setup_names_old_settings_that_are_not_valid(self) -> None:
        message = (
            "Some settings in config.env are not valid: SCRAPE_INTERVAL must be between 15 "
            "and 1440."
        )
        created: list[bool] = []

        def create(route: Route) -> None:
            created.append(True)
            route.fulfill(json={"ok": True, "warnings": ["x"], "message": message})

        self.serve(
            {
                ("GET", "/api/me"): lambda r: r.fulfill(json=me_body(authenticated=False)),
                ("GET", "/api/setup/status"): lambda r: r.fulfill(
                    json={"setup_complete": bool(created)}
                ),
                ("POST", "/api/setup"): create,
            }
        )
        page = self.page
        self.goto("/setup")
        page.get_by_label("Setup code").fill("abcd-efgh-jkmn")
        page.get_by_label("Username").fill("owner_1")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_label("Confirm Password").fill(PASSWORD)
        page.get_by_role("button", name="Create Account").click()
        expect(
            page.get_by_text(f"Account created. Sign in with your new account. {message}")
        ).to_be_visible()
        expect(page).to_have_url(re.compile(r"/login$"))

    def test_setup_that_could_not_save_shows_the_reason(self) -> None:
        reason = "The account was not created, because the settings could not be saved: disk full"
        self.serve(
            {
                ("GET", "/api/me"): lambda r: r.fulfill(json=me_body(authenticated=False)),
                ("GET", "/api/setup/status"): lambda r: r.fulfill(json={"setup_complete": False}),
                ("POST", "/api/setup"): lambda r: r.fulfill(status=500, json={"error": reason}),
            }
        )
        page = self.page
        self.goto("/setup")
        page.get_by_label("Setup code").fill("abcd-efgh-jkmn")
        page.get_by_label("Username").fill("owner_1")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_label("Confirm Password").fill(PASSWORD)
        page.get_by_role("button", name="Create Account").click()
        expect(page.get_by_text(reason)).to_be_visible()
        expect(page).to_have_url(re.compile(r"/setup$"))
