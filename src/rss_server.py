"""
BIND RSS Feed Server

Lightweight Flask server that reads from SQLite and serves:
- RSS 2.0 feed at /feed.xml
- React SPA at /* (served from static/dist/)
- JSON API at /api/*
- Health check at /health
"""

import fcntl
import hmac
import logging
import math
import os
import pathlib
import secrets
import subprocess
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, TypeVar, cast
from urllib.parse import urlsplit
from xml.sax.saxutils import escape, quoteattr

from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    request,
    send_from_directory,
    session,
)

from src.config_manager import ConfigLockError, ConfigManager, ConfigUnreadable, LiveConfig
from src.core.magnet import generate_magnet
from src.core.scraper import BindScraper
from src.core.storage import MagnetStore, strip_xml_control_chars
from src.core.tracker_manager import TrackerManager
from src.healthcheck import HEARTBEAT_MAX_AGE_S
from src.proxy_mask import PROXY_KEYS, mask_proxies, unmask_proxies
from src.security import (
    BUSY_MESSAGE,
    CODE_NEEDED_MESSAGE,
    DEVICE_COOKIE,
    DEVICE_DAYS,
    SESSION_ABSOLUTE_DAYS,
    SESSION_IDLE_MINUTES,
    WRONG_CODE_MESSAGE,
    AccountNotSaved,
    AuthResult,
    backup_codes_left,
    begin_totp_setup,
    change_password,
    check_new_account,
    check_password,
    check_session,
    disable_totp,
    end_session,
    forget_device,
    get_client_ip,
    get_data_dir,
    get_logs_dir,
    get_security_log_path,
    ip_allowlist_middleware,
    is_setup_complete,
    is_trusted_proxy,
    list_remembered_devices,
    list_sessions,
    load_credentials,
    lockout_message,
    log_security_event,
    logged_path,
    new_pending_sign_in,
    pending_sign_in_valid,
    reauthenticate,
    replace_backup_codes,
    revoke_all_sessions,
    revoke_session,
    save_credentials,
    should_log_event,
    start_session,
    totp_enabled,
    trusted_device_id,
    verify_second_factor,
)
from src.setup_code import WrongCodes, code_available, code_is_right

logger = logging.getLogger("rss_server")

_probe_cache: dict[str, Any] = {"result": None, "expires": 0.0}
_current_dir = os.path.dirname(os.path.abspath(__file__))
_SPA_DIST = os.path.join(_current_dir, "static", "dist")
_FRONTEND_DIR = os.path.join(os.path.dirname(_current_dir), "frontend")


def _run_npm(args: list[str], cwd: str) -> bool:
    try:
        result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error("npm %s failed:\n%s", " ".join(args[1:]), result.stderr or result.stdout)
            return False
        return True
    except FileNotFoundError:
        logger.error("'npm' not found — install Node.js or run: cd frontend && npm run build")
        return False
    except Exception as e:
        logger.error("Frontend build error: %s", e)
        return False


def _build_frontend() -> None:
    if os.path.isfile(os.path.join(_SPA_DIST, "index.html")):
        return
    if not os.path.isdir(_FRONTEND_DIR):
        logger.warning(
            "Frontend source directory not found at %s — skipping auto-build", _FRONTEND_DIR
        )
        return
    if not os.path.isdir(os.path.join(_FRONTEND_DIR, "node_modules")):
        logger.info("Installing frontend dependencies (first run)...")
        if not _run_npm(["npm", "ci"], _FRONTEND_DIR):
            return
    logger.info("Frontend not built — running 'npm run build' (this may take ~30s)...")
    if _run_npm(["npm", "run", "build"], _FRONTEND_DIR):
        logger.info("Frontend build complete.")


_build_frontend()

app = Flask(__name__, template_folder=os.path.join(_current_dir, "templates"))


def _resolve_secret_key(data_dir: str) -> str:
    env_key = os.getenv("FLASK_SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(data_dir, ".secret_key")
    try:
        if os.path.isfile(key_file):
            with open(key_file, encoding="utf-8") as _kf:
                fcntl.flock(_kf, fcntl.LOCK_SH)
                stored = _kf.read().strip()
            if stored:
                return stored

        os.makedirs(data_dir, exist_ok=True)
        with open(
            key_file,
            "a+",
            encoding="utf-8",
            opener=lambda path, flags: os.open(path, flags, 0o600),
        ) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            stored = f.read().strip()
            if stored:
                return stored
            key = secrets.token_hex(32)
            os.fchmod(f.fileno(), 0o600)
            f.write(key)
            f.flush()
        logger.warning(
            "FLASK_SECRET_KEY not set — auto-generated and saved to %s. "
            "Set FLASK_SECRET_KEY env var to pin this value.",
            key_file,
        )
        return key
    except OSError:
        key = secrets.token_hex(32)
        logger.critical(
            "FLASK_SECRET_KEY not set and data dir is not writable — using an "
            "EPHEMERAL key. Sessions reset on every restart, and under gunicorn "
            "EACH worker generates its own key, so sessions/CSRF tokens signed by "
            "one worker are rejected by the others (login appears to fail at "
            "random). Set FLASK_SECRET_KEY or fix data-dir permissions."
        )
        return key


# Live view of config.env for this process (SEC-2): managed keys are read
# through it at request time, so Settings-page changes to e.g. BIND_AUTH_ENABLED
# apply within seconds without a restart. Keys present in the real process
# environment at import time stay pinned for the process lifetime (operator
# contract). config.env is NO LONGER seeded into os.environ (ARCH-2/SEC-2):
# values that merely originated from the file must not shadow later file edits.
live_config = LiveConfig()

# Resolve the secret key through live_config: the key-file location is derived
# from BIND_DB_PATH, which an operator may set only in config.env, not the
# process environment (SEC-6 ordering fix).
app.secret_key = _resolve_secret_key(
    os.path.dirname(os.path.abspath(live_config.get("BIND_DB_PATH")))
)

app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Startup-only read: Flask copies cookie config at request time, but flipping
# cookie security live would invalidate sessions mid-flight — restart to apply.
app.config["SESSION_COOKIE_SECURE"] = live_config.get("BIND_COOKIE_SECURE").lower() == "true"
# While the settings file cannot be read, whether the cookie must be secure is
# not known either. Then it is read once more after the repair (see below).
_cookie_setting = {"known": live_config.problem() is None}
# The cookie lives as long as the longest session; the server-side record
# decides whether it still signs anyone in (idle and absolute limits).
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=SESSION_ABSOLUTE_DAYS)


# The single-page app loads only its own scripts, styles, fonts and API. Mantine
# writes inline styles, so styles allow 'unsafe-inline'; scripts do not.
_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


# The page needs none of these browser features.
_PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"


@app.before_request
def _finish_cookie_setting() -> None:
    if not _cookie_setting["known"] and live_config.problem() is None:
        secure = live_config.get("BIND_COOKIE_SECURE").lower() == "true"
        app.config["SESSION_COOKIE_SECURE"] = secure
        _cookie_setting["known"] = True


@app.errorhandler(ConfigUnreadable)
def _settings_unreadable(error: ConfigUnreadable) -> Any:
    result = " Nothing was saved." if request.method == "POST" else ""
    return jsonify({"ok": False, "message": f"{error}.{result}"}), 503


@app.after_request
def _add_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Content-Security-Policy", _CONTENT_SECURITY_POLICY)
    response.headers.setdefault("Permissions-Policy", _PERMISSIONS_POLICY)
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    if request.path != "/feed.xml":
        # Feed readers on other sites may fetch the feed; nothing else is shared.
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    if app.config["SESSION_COOKIE_SECURE"]:
        # Only when BIND is reached over HTTPS (BIND_COOKIE_SECURE=true):
        # browsers then refuse plain HTTP to this host for a year.
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# Startup-only read: the store/data dir cannot move while the process runs.
BIND_DB_PATH = live_config.get("BIND_DB_PATH")
FEED_TITLE = "BIND - Book Indexing Network"
FEED_DESCRIPTION = "Automatically collected audiobook magnet links"
MAX_ITEMS = 100
# Upper bound for ?page=: keeps (page - 1) * per_page far inside SQLite's
# 64-bit integer range. A page this high is simply empty.
MAX_PAGE = 1_000_000

_data_dir = os.path.dirname(os.path.abspath(BIND_DB_PATH))
tracker_manager = TrackerManager(_data_dir)
store = MagnetStore(BIND_DB_PATH)

ip_allowlist_middleware(app, live_config)


# =============================================================================
# CSRF Protection
# =============================================================================


def generate_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return cast(str, session["csrf_token"])


def _validate_csrf_form() -> None:
    token = session.get("csrf_token")
    form_token = request.form.get("csrf_token")
    # Guard for None before compare_digest (it raises on None) and use a
    # constant-time comparison to avoid leaking the token via timing.
    if (
        not token
        or not form_token
        or not form_token.isascii()
        or not hmac.compare_digest(token, form_token)
    ):
        _log_rate_limited("CSRF_FAILED", f"path={logged_path(request.path)}")
        abort(403, description="CSRF token missing or invalid.")


_CSRF_MESSAGE = (
    "The page's security token is missing or out of date. Reload the page and try again."
)


def _validate_csrf_json() -> Any:
    """None when the X-CSRF-Token header is right, else the JSON refusal (403)."""
    token = session.get("csrf_token")
    request_token = request.headers.get("X-CSRF-Token")
    if (
        not token
        or not request_token
        or not request_token.isascii()
        or not hmac.compare_digest(token, request_token)
    ):
        _log_rate_limited("CSRF_FAILED", f"path={logged_path(request.path)}")
        # "reason" lets the page fetch a fresh token and send the request again.
        return jsonify(
            {"ok": False, "error": _CSRF_MESSAGE, "message": _CSRF_MESSAGE, "reason": "csrf"}
        ), 403
    return None


def _log_rate_limited(event: str, details: str) -> None:
    """Write an event any visitor can cause: once a minute per address and type."""
    client_ip = get_client_ip(request)
    if should_log_event(event, client_ip):
        log_security_event(event, "-", client_ip, details)


app.jinja_env.globals["csrf_token"] = generate_csrf_token


@app.before_request
def check_setup_required() -> Any:
    # API calls, static files, and feed/health manage their own state
    if (
        request.path.startswith("/api/")
        or request.path.startswith("/static/")
        or request.path in ["/health", "/feed.xml"]
    ):
        return None
    # React SPA handles the client-side setup redirect; this is a server-side safety net.
    # With sign-in turned off no account is needed, so nobody is sent there.
    if (
        request.path not in ["/setup"]
        and not is_setup_complete()
        and live_config.get_bool("BIND_AUTH_ENABLED")
    ):
        return redirect("/setup")
    return None


# =============================================================================
# Origin check
# =============================================================================

_DEFAULT_PORTS = {"http": 80, "https": 443}
_ORIGIN_REJECTED_MESSAGE = (
    "This request came from a page on another address, so it was refused. "
    "If you open BIND through another address or a reverse proxy, set BASE_URL "
    "to that address, or list the proxy in BIND_TRUSTED_PROXIES."
)


def _host_key(netloc: str, scheme: str = "") -> str | None:
    """
    ``host[:port]`` in one comparable form, or None when it is not a plain host.

    The port is left out when it is the default of ``scheme`` (the scheme
    itself is not compared: TLS may end at a proxy). Anything with user
    info, spaces or a bad port is None, so a malformed value never matches.
    """
    if not netloc or len(netloc) > 300 or not netloc.isascii() or "@" in netloc:
        return None
    if any(ch.isspace() or ch in ",/\\?#" for ch in netloc):
        return None
    try:
        parts = urlsplit("//" + netloc)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS.get(scheme):
        return host
    return f"{host}:{port}"


def _url_host_key(url: str, *, origin: bool = False) -> str | None:
    """The host key of an http(s) URL; with ``origin``, nothing may follow the host."""
    if not url or len(url) > 4096 or not url.isascii() or any(ch.isspace() for ch in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        return None
    if origin and (parts.path or parts.query or parts.fragment or url.endswith(("?", "#"))):
        return None
    return _host_key(parts.netloc, scheme)


def _allowed_hosts() -> set[str]:
    """The addresses a browser may send a POST from: this one, the proxy's, BASE_URL's."""
    allowed = {_host_key(request.host)}
    forwarded = request.headers.get("X-Forwarded-Host")
    if forwarded and is_trusted_proxy((request.remote_addr or "").strip()):
        # The first entry is the address the browser used.
        allowed.add(_host_key(forwarded.split(",")[0].strip()))
    base_url = live_config.get("BASE_URL")
    if base_url:
        allowed.add(_url_host_key(base_url.strip()))
    allowed.discard(None)
    return cast(set[str], allowed)


def _origin_problem() -> str | None:
    """
    None when the POST may go on, else what was wrong (for the security log).

    ``Origin`` is checked when present, else ``Referer``. Both absent is
    allowed (a client that is not a browser; the CSRF token still applies).
    ``Origin: null`` and malformed values are refused.
    """
    origin = request.headers.get("Origin")
    if origin is not None:
        if origin.strip().lower() == "null":
            return "origin=null"
        key, source = _url_host_key(origin.strip(), origin=True), "origin"
        shown = origin
    else:
        referer = request.headers.get("Referer")
        if referer is None:
            return None
        key, source = _url_host_key(referer.strip()), "referer"
        shown = referer
    if key is None:
        return f"{source}=malformed"
    if key in _allowed_hosts():
        return None
    return f"{source}={shown[:200]}"


@app.before_request
def check_origin() -> Any:
    """Refuse a POST sent by a page on another address (in addition to the CSRF token)."""
    if request.method != "POST":
        return None
    problem = _origin_problem()
    if problem is None:
        return None
    _log_rate_limited("ORIGIN_REJECTED", f"{problem} path={logged_path(request.path)}")
    if request.path.startswith("/api/"):
        return jsonify(
            {"ok": False, "error": _ORIGIN_REJECTED_MESSAGE, "message": _ORIGIN_REJECTED_MESSAGE}
        ), 403
    return Response(_ORIGIN_REJECTED_MESSAGE, status=403, mimetype="text/plain")


@app.before_request
def csrf_protect() -> Any:
    if request.method != "POST":
        return None
    if request.path.startswith("/api/"):
        return _validate_csrf_json()
    _validate_csrf_form()
    return None


# =============================================================================
# Auth decorators
# =============================================================================

F = TypeVar("F", bound=Callable[..., Any])


# Requests a page makes on its own (timers, polling) send this header. They
# never extend a session, so a page left open still signs out when idle.
BACKGROUND_HEADER = "X-BIND-Background"


def _session_status() -> tuple[bool, str | None]:
    """
    Whether this request carries a signed-in session, checked once per request.

    The signed cookie holds the session id and the binding (salt and epoch);
    the record in credentials.json must exist and be within the idle and
    absolute limits. Returns (signed_in, reason) with reason "idle" or
    "expired" when the session ended by time.
    """
    cached = g.get("bind_session_status")
    if cached is not None:
        return cast(tuple[bool, str | None], cached)
    status: tuple[bool, str | None] = (False, None)
    sid = session.get("sid")
    if sid:
        status = check_session(
            load_credentials(),
            sid,
            session.get("binding"),
            ip=get_client_ip(request),
            touch=request.headers.get(BACKGROUND_HEADER) != "1",
        )
    g.bind_session_status = status
    return status


def _authenticated_session() -> bool:
    return _session_status()[0]


def _trusted_device() -> str | None:
    """The trusted device this browser's ``bind_device`` cookie proves, checked once."""
    if "bind_device" not in g:
        g.bind_device = trusted_device_id(load_credentials(), request.cookies.get(DEVICE_COOKIE))
    return cast(str | None, g.bind_device)


def _set_device_cookie(response: Response, value: str) -> None:
    response.set_cookie(
        DEVICE_COOKIE,
        value,
        max_age=int(timedelta(days=DEVICE_DAYS).total_seconds()),
        path="/",
        secure=bool(app.config["SESSION_COOKIE_SECURE"]),
        httponly=True,
        samesite="Strict",
    )


def _auth_required_response() -> tuple[Response, int]:
    body: dict[str, Any] = {"error": "Authentication required"}
    reason = _session_status()[1]
    if reason:
        body["reason"] = reason
    return jsonify(body), 401


def requires_session_auth(f: F) -> F:
    @wraps(f)
    def decorated(*args: Any, **kwargs: Any) -> Any:
        # Read live per request (SEC-2): a Settings-page change to
        # BIND_AUTH_ENABLED applies within seconds, no restart.
        if not live_config.get_bool("BIND_AUTH_ENABLED"):
            return f(*args, **kwargs)
        if not _authenticated_session():
            return _auth_required_response()
        return f(*args, **kwargs)

    return cast(F, decorated)


# =============================================================================
# Helpers
# =============================================================================


def _date_to_rfc2822(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return dt.strftime("%a, %d %b %Y %H:%M:%S GMT")
    except ValueError:
        return datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")


def _enrich(rows: list[dict[str, Any]], trackers: list[str]) -> list[dict[str, Any]]:
    enriched = []
    for r in rows:
        enriched.append(
            {
                **r,
                "hash": r["info_hash"],
                "date": r["collected_date"],
                "magnet": generate_magnet(r["info_hash"], r["title"], trackers),
            }
        )
    return enriched


config_manager = ConfigManager()


def check_daemon_status() -> tuple[str, str, float]:
    try:
        interval = live_config.get_int("SCRAPE_INTERVAL")

        # Primary signal: the daemon's heartbeat row in the shared SQLite DB —
        # the only channel both processes share in every deployment mode (ARCH-1).
        hb = store.last_heartbeat()
        if hb is not None:
            beat_at = datetime.fromisoformat(hb["beat_at"])
            if beat_at.tzinfo is None:
                beat_at = beat_at.replace(tzinfo=timezone.utc)
            ts = beat_at.timestamp()
            age_s = (datetime.now(timezone.utc) - beat_at).total_seconds()
            if 0 <= age_s <= HEARTBEAT_MAX_AGE_S:
                if hb["state"] == "disabled":
                    return "online", "Scraping disabled", ts
                return "online", f"Active ({hb['state']}, beat {int(age_s)}s ago)", ts
            if age_s < 0:
                return "offline", "Heartbeat timestamp is in the future", ts
            return "offline", f"No heartbeat for {int(age_s)}s", ts

        # Fallback: no heartbeat row (old daemon, or before its first beat).
        # Degrade to the legacy log-mtime heuristic so a new RSS server against an
        # old daemon does not report a dead daemon.
        # REMOVE in the release after daemon heartbeat ships.
        log_path = os.path.join(get_logs_dir(), "bind.log")
        if not os.path.exists(log_path):
            return "unknown", "Log file not found", 0
        mtime = os.path.getmtime(log_path)
        last_active = datetime.fromtimestamp(mtime, tz=timezone.utc)
        diff_minutes = (datetime.now(timezone.utc) - last_active).total_seconds() / 60
        if diff_minutes < (interval * 2) + 5:
            return "online", f"Active (Last job: {int(diff_minutes)}m ago)", mtime
        return "offline", f"Stalled (Last job: {int(diff_minutes)}m ago)", mtime
    except Exception as e:
        logger.warning("Error checking daemon status: %s", e)
        return "unknown", "Error checking daemon status", 0


# =============================================================================
# Non-UI routes (unchanged)
# =============================================================================


@app.route("/feed.xml")
def feed() -> Response:
    current_trackers = tracker_manager.get_trackers()
    rows = store.recent(limit=MAX_ITEMS)
    magnets = _enrich(rows, current_trackers)
    base_url = live_config.get("BASE_URL") or f"http://{request.host}"

    rss_items = []
    for magnet in magnets:
        pub_date = _date_to_rfc2822(magnet["date"])
        guid = magnet["hash"]
        magnet_escaped = escape(magnet["magnet"])
        # XML 1.0 forbids most control characters, even inside CDATA; a title
        # stored by an older version may still hold them.
        title_safe = strip_xml_control_chars(magnet["title"]).replace("]]>", "]]]]><![CDATA[>")

        item = f"""
        <item>
            <title><![CDATA[{title_safe}]]></title>
            <link>{magnet_escaped}</link>
            <guid isPermaLink="false">{escape(guid)}</guid>
            <pubDate>{pub_date}</pubDate>
            <description><![CDATA[Magnet link for: {title_safe}]]></description>
        </item>
        """
        rss_items.append(item.strip())

    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
    <channel>
        <title>{escape(FEED_TITLE)}</title>
        <link>{escape(base_url)}</link>
        <description>{escape(FEED_DESCRIPTION)}</description>
        <language>en-us</language>
        <lastBuildDate>{datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")}</lastBuildDate>
        <atom:link href={quoteattr(base_url + "/feed.xml")} rel="self" type="application/rss+xml" />

        {"".join(rss_items)}
    </channel>
</rss>
"""
    return Response(rss_xml, mimetype="application/rss+xml")


@app.route("/health")
def health() -> dict[str, Any]:
    # DB-only: a container HEALTHCHECK target must not depend on a third party's
    # reachability or block on a 10s outbound probe. The ABB probe moved to
    # /api/stats (authenticated, polled). (DEP-2)
    db_stats = store.stats()
    daemon_status, _, _ = check_daemon_status()
    return {
        "status": "ok",
        "magnet_count": db_stats["total"],
        "last_date": db_stats["last_date"],
        "daemon": daemon_status,
    }


# =============================================================================
# JSON API — Auth
# =============================================================================


def _json_fields(*string_fields: str) -> dict[str, Any]:
    """Require an object and validate fields consumed as strings by a route."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or any(
        key in data and not isinstance(data[key], str) for key in string_fields
    ):
        abort(400, description="Invalid JSON fields.")
    return data


@app.route("/api/csrf-token")
def api_csrf_token() -> Any:
    return jsonify({"csrf_token": generate_csrf_token()})


def _auth_refusal(
    result: AuthResult, wrong: str, wrong_status: int = 401, **extra: Any
) -> tuple[Response, int]:
    """JSON answer for a failed password check: busy, locked or wrong."""
    if result.busy:
        message, status = BUSY_MESSAGE, 503
    elif result.locked:
        # Say so when the refusal is a lockout, so a locked-out owner is not
        # left guessing. The answer is the same for a right and a wrong
        # password, so it tells an attacker nothing the lockout has not shown.
        message, status = lockout_message(result.minutes), 429
    else:
        message, status = wrong, wrong_status
    return jsonify({"ok": False, "error": message, "message": message, **extra}), status


@app.route("/api/login", methods=["POST"])
def api_login() -> Any:
    data = _json_fields("username", "password")
    username = data.get("username", "")
    password = data.get("password", "")
    client_ip = get_client_ip(request)
    device = _trusted_device()
    result = check_password(username, password, client_ip, device_id=device, purpose="login")
    if not result.ok:
        return _auth_refusal(result, "Invalid credentials")
    # Decided from the record the password was checked against, never from
    # another read: a read that fails must not mean "two-step sign-in is off".
    if result.totp_required:
        # The password is right, but the browser is not signed in until the
        # code is too. The cookie only remembers that the password step was
        # passed (5 minutes, this binding); it holds no session.
        session.clear()
        session["pending_2fa"] = new_pending_sign_in(result.binding, device)
        generate_csrf_token()
        return jsonify({"ok": True, "two_factor_required": True})
    return _finish_sign_in(client_ip, result.binding, device)


_PENDING_EXPIRED_MESSAGE = "The sign-in took too long. Enter your password again."


@app.route("/api/login/2fa", methods=["POST"])
def api_login_2fa() -> Any:
    data = _json_fields("code")
    pending = session.get("pending_2fa")
    if not pending_sign_in_valid(pending, load_credentials()):
        session.pop("pending_2fa", None)
        return jsonify(
            {
                "ok": False,
                "error": _PENDING_EXPIRED_MESSAGE,
                "message": _PENDING_EXPIRED_MESSAGE,
                "reason": "pending_expired",
            }
        ), 401
    code = data.get("code", "")
    if not code:
        return jsonify(
            {"ok": False, "error": CODE_NEEDED_MESSAGE, "message": CODE_NEEDED_MESSAGE}
        ), 400
    client_ip = get_client_ip(request)
    device = _trusted_device()
    result = verify_second_factor(code, client_ip, device_id=device, purpose="login")
    if not result.ok:
        if result.unavailable:
            session.pop("pending_2fa", None)
            return jsonify(
                {
                    "ok": False,
                    "error": _PENDING_EXPIRED_MESSAGE,
                    "message": _PENDING_EXPIRED_MESSAGE,
                    "reason": "pending_expired",
                }
            ), 401
        return _auth_refusal(result, WRONG_CODE_MESSAGE)
    return _finish_sign_in(
        client_ip, cast(dict[str, Any], pending)["binding"], device, second_factor_done=True
    )


def _finish_sign_in(
    client_ip: str, binding: str, device: str | None, *, second_factor_done: bool = False
) -> Any:
    """
    Start a server-side session for a complete sign-in and hand out its cookies.

    The browser becomes (or stays) a trusted device: a valid device cookie
    is kept and sent again so it lasts another 90 days; otherwise a new one
    is made.
    """
    try:
        started = start_session(
            client_ip,
            request.headers.get("User-Agent", ""),
            binding,
            device_id=device,
            second_factor_done=second_factor_done,
        )
    except AccountNotSaved:
        # Exactly the answer a wrong password gets while failures cannot be
        # saved (no cookie change either), so it does not show the password
        # was right.
        return _auth_refusal(AuthResult(ok=False, busy=True), "")
    if started is None:
        # The account changed between the password check and now (password
        # changed, or signed out everywhere), or it could not be saved.
        session.clear()
        message = "Sign-in could not be completed. Try again."
        return jsonify({"ok": False, "error": message, "message": message}), 409
    # Session-fixation hygiene (SEC-9): drop any pre-auth session before
    # marking authenticated. Then rotate the CSRF token (SEC-8) so a token
    # issued pre-login does not survive privilege elevation.
    session.clear()
    session["sid"] = started.sid
    session["binding"] = binding
    session.permanent = True
    generate_csrf_token()
    response = jsonify({"ok": True})
    device_cookie = started.device_cookie or request.cookies.get(DEVICE_COOKIE)
    if device_cookie:
        _set_device_cookie(response, device_cookie)
    return response


def _account_name() -> str:
    return str(load_credentials().get("username", "-"))


@app.route("/api/logout", methods=["POST"])
def api_logout() -> Any:
    # Deleting the server-side record ends this session for every copy of
    # the cookie, which clearing the browser's cookie cannot do. Only a valid
    # cookie names a record, so a visitor cannot sign anyone else out.
    # Other sessions (other browsers) stay signed in.
    signed_in = _authenticated_session()
    sid = session.get("sid")
    if sid and (signed_in or _session_status()[1]):
        if not end_session(sid):
            # Keep the cookie so the browser can retry the same revocation.
            logger.error("Could not save sign-out to the account file")
            return jsonify({"ok": False, "message": "Could not save sign-out. Try again."}), 503
    if signed_in:
        log_security_event("LOGOUT", _account_name(), get_client_ip(request))
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/me")
def api_me() -> Any:
    auth_enabled = live_config.get_bool("BIND_AUTH_ENABLED")
    signed_in, reason = _session_status() if auth_enabled else (False, None)
    authenticated = not auth_enabled or signed_in
    creds = load_credentials() if signed_in else {}
    body: dict[str, Any] = {
        "authenticated": authenticated,
        "auth_enabled": auth_enabled,
        "username": creds.get("username") if signed_in else None,
        "totp_enabled": totp_enabled(creds),
        "idle_minutes": SESSION_IDLE_MINUTES,
    }
    if auth_enabled and not signed_in and reason:
        body["reason"] = reason
    return jsonify(body)


# =============================================================================
# JSON API — Sessions (signed-in devices)
# =============================================================================

_NO_SESSIONS_MESSAGE = "Sign-in is turned off, so there are no sessions."


def _sessions_off() -> Any:
    return jsonify({"ok": False, "message": _NO_SESSIONS_MESSAGE}), 400


@app.route("/api/sessions")
@requires_session_auth
def api_sessions() -> Any:
    if not live_config.get_bool("BIND_AUTH_ENABLED"):
        return jsonify({"sessions": [], "remembered": []})
    creds = load_credentials()
    return jsonify(
        {
            "sessions": list_sessions(creds, session.get("sid")),
            "remembered": list_remembered_devices(creds),
        }
    )


@app.route("/api/sessions/<session_id>/revoke", methods=["POST"])
@requires_session_auth
def api_session_revoke(session_id: str) -> Any:
    if not live_config.get_bool("BIND_AUTH_ENABLED"):
        return _sessions_off()
    if len(session_id) != 16 or not session_id.isascii():
        return jsonify({"ok": False, "message": "No such session."}), 404
    removed = revoke_session(session_id)
    if removed is None:
        return jsonify({"ok": False, "message": "No such session."}), 404
    # Also true when this browser's session ended with the device it shares.
    own_sid = session.get("sid")
    current = removed["sid"] == own_sid or own_sid not in load_credentials().get("sessions", {})
    name, client_ip = _account_name(), get_client_ip(request)
    log_security_event("SESSION_REVOKED", name, client_ip, f"session={session_id}")
    if removed.get("device"):
        log_security_event("DEVICE_FORGOTTEN", name, client_ip, f"device={removed['device']}")
    if current:
        session.clear()
    return jsonify({"ok": True, "current": current, "message": "Signed out on that device."})


@app.route("/api/devices/<device_id>/forget", methods=["POST"])
@requires_session_auth
def api_device_forget(device_id: str) -> Any:
    if not live_config.get_bool("BIND_AUTH_ENABLED"):
        return _sessions_off()
    if not forget_device(device_id):
        return jsonify({"ok": False, "message": "No such device."}), 404
    log_security_event(
        "DEVICE_FORGOTTEN", _account_name(), get_client_ip(request), f"device={device_id}"
    )
    return jsonify({"ok": True, "message": "Device forgotten."})


@app.route("/api/sessions/revoke-all", methods=["POST"])
@requires_session_auth
def api_sessions_revoke_all() -> Any:
    if not live_config.get_bool("BIND_AUTH_ENABLED"):
        return _sessions_off()
    name = _account_name()
    if not revoke_all_sessions():
        return jsonify({"ok": False, "message": "Could not save. Nobody was signed out."}), 500
    log_security_event("SESSIONS_REVOKED_ALL", name, get_client_ip(request))
    session.clear()
    return jsonify({"ok": True, "message": "Signed out everywhere, this browser included."})


# =============================================================================
# JSON API — Setup
# =============================================================================


@app.route("/api/setup/status")
def api_setup_status() -> Any:
    return jsonify({"setup_complete": is_setup_complete()})


wrong_setup_codes = WrongCodes()


def _setup_code_refusal(code: str) -> Any:
    """None when ``code`` is the one in the log, else the JSON refusal.

    A right code always passes. Refusing it after other people's wrong codes
    would let them keep the owner out (see src/setup_code.py).
    """
    if not code_available():
        message = "BIND has no setup code. Restart BIND, then use the code it prints in its log."
        return jsonify({"error": message}), 503
    if code_is_right(code):
        return None
    if not code.strip():
        message = "Enter the setup code. BIND prints it in its log at every start."
        return jsonify({"error": message}), 403
    _log_rate_limited("SETUP_CODE_WRONG", "first-run setup refused")
    if wrong_setup_codes.too_many(get_client_ip(request)):
        message = (
            "Too many wrong setup codes from this address. "
            "Use the newest code in BIND's log; that one is still accepted."
        )
        return jsonify({"error": message}), 429
    message = (
        "The setup code is wrong. BIND prints a new code in its log at every start, "
        "and only the newest one works."
    )
    return jsonify({"error": message}), 403


def _setup_already_complete() -> Any:
    log_security_event("SETUP_REJECTED", "-", get_client_ip(request), "setup already complete")
    return jsonify({"error": "Setup already complete"}), 400


@app.route("/api/setup", methods=["POST"])
def api_setup() -> Any:
    if is_setup_complete():
        return _setup_already_complete()
    data = _json_fields("username", "password", "confirm_password", "setup_code")
    refusal = _setup_code_refusal(data.get("setup_code", ""))
    if refusal is not None:
        return refusal
    username = data.get("username", "").strip()
    password = data.get("password", "")
    confirm_password = data.get("confirm_password", "")
    if password != confirm_password:
        return jsonify({"error": "Passwords do not match."}), 400
    success, message = check_new_account(username, password)
    if not success:
        return jsonify({"error": message}), 400
    # Collection starts once an account exists, unless it is switched off, and
    # the owner chooses when it starts. So the settings are saved first, and
    # without them no account is created. The settings lock also makes a second
    # setup wait here and then find the account of the first.
    try:
        with config_manager.locked():
            if is_setup_complete():
                return _setup_already_complete()
            initial_config = config_manager.read_config()
            initial_config["SCRAPING_ENABLED"] = "false"
            # An old setting that is not valid stays as it is and blocks
            # nothing here; the new owner is told which one it is.
            invalid = list(config_manager.invalid_settings().values())
            write_ok, write_msg = config_manager.write_config(
                initial_config, changed=("SCRAPING_ENABLED",)
            )
            if write_ok:
                success, message = save_credentials(username, password, ip=get_client_ip(request))
    except (ConfigLockError, ConfigUnreadable) as e:
        write_ok, write_msg = False, str(e)
    if not write_ok:
        return jsonify(
            {
                "error": "The account was not created, because the settings "
                f"could not be saved: {write_msg}"
            }
        ), 500
    if not success:
        return jsonify({"error": message}), 400
    if not invalid:
        return jsonify({"ok": True})
    for problem in invalid:
        logger.warning("A setting in %s is not valid: %s", config_manager.config_path, problem)
    return jsonify(
        {
            "ok": True,
            "warnings": invalid,
            "message": "Some settings in config.env are not valid: "
            + " ".join(invalid)
            + " Correct them on the Settings page or in the file before you start collecting.",
        }
    )


# =============================================================================
# JSON API — Magnets
# =============================================================================


@app.route("/api/magnets")
@requires_session_auth
def api_magnets() -> Any:
    query = request.args.get("q", "").strip()
    try:
        page = min(MAX_PAGE, max(1, int(request.args.get("page", 1))))
    except ValueError:
        page = 1
    per_page = 50
    current_trackers = tracker_manager.get_trackers()
    rows, total_count = store.search(query=query or None, page=page, per_page=per_page)
    magnets = _enrich(rows, current_trackers)
    total_pages = math.ceil(total_count / per_page) if total_count else 1
    return jsonify(
        {
            "magnets": magnets,
            "query": query,
            "page": page,
            "total_pages": total_pages,
            "total_count": total_count,
        }
    )


@app.route("/api/stats")
@requires_session_auth
def api_stats() -> Any:
    status, message, _ = check_daemon_status()
    db_stats = store.stats()
    current_trackers = tracker_manager.get_trackers()
    recent_rows = store.recent(limit=20)
    recent_magnets = _enrich(recent_rows, current_trackers)
    # Same effective view the daemon uses (env-pinned > config.env > default),
    # so the dashboard can never disagree with the daemon about this flag.
    scraping_enabled = live_config.get_bool("SCRAPING_ENABLED")
    # ABB reachability probe (cached 5 min) — relocated here from /health (DEP-2).
    # Switched off means no contact with the target site, the probe included.
    target_probe = None
    if scraping_enabled:
        if time.monotonic() > _probe_cache["expires"]:
            _probe_cache["result"] = BindScraper().probe_target()
            _probe_cache["expires"] = time.monotonic() + 300
        target_probe = _probe_cache["result"]
    return jsonify(
        {
            "system_status": status,
            "status_message": message,
            "magnet_count": db_stats["total"],
            "recent_magnets": recent_magnets,
            "server_time": datetime.now(timezone.utc)
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z"),
            "scraping_enabled": scraping_enabled,
            "target_probe": target_probe,
        }
    )


# =============================================================================
# JSON API — Metrics (auth required)
# =============================================================================


@app.route("/api/metrics")
@requires_session_auth
def api_metrics() -> Any:
    db_stats = store.stats()
    runs = store.scrape_runs(limit=30)
    total_runs = len(runs)
    # The database keeps the original four outcomes for older versions.
    # Expose mixed saves separately so the UI and rate agree on full success.
    runs_out = [
        {
            "run_at": run_at,
            "result": "partial" if result == "success" and failed else result,
            "new_items": saved,
            "failed_items": failed,
            "duration": duration,
        }
        for run_at, result, saved, duration, failed in runs
    ]
    success_count = sum(1 for run in runs_out if run["result"] == "success")
    success_rate = round(success_count / total_runs * 100) if total_runs else None
    return jsonify(
        {
            "stats": db_stats,
            "runs": runs_out,
            "success_rate": success_rate,
            "daily_counts": store.daily_counts(),
            "now": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    )


# =============================================================================
# JSON API — Settings (auth required)
# =============================================================================


@app.route("/api/settings", methods=["GET"])
@requires_session_auth
def api_settings_get() -> Any:
    config = config_manager.read_config()
    # A key set on the container wins over the file: show the value that is
    # really in effect and tell the page which keys it cannot change.
    pinned = live_config.pinned_keys()
    for key in pinned:
        if key in config:
            config[key] = live_config.get(key)
    # A signed-in page never gets a stored proxy password back.
    for key in PROXY_KEYS:
        if config.get(key):
            config[key] = mask_proxies(config[key])
    trackers = tracker_manager.get_trackers()
    return jsonify(
        {
            "config": config,
            "pinned": pinned,
            "trackers_text": "\n".join(trackers),
        }
    )


# Switching one of these off weakens protection, so it needs the password.
# Value: (security log event when switched off, when switched back on).
_PROTECTION_KEYS = {
    "BIND_AUTH_ENABLED": ("AUTH_DISABLED", "AUTH_ENABLED"),
    "BIND_IP_FILTER": ("IP_FILTER_DISABLED", "IP_FILTER_ENABLED"),
}


def _confirm_identity(
    data: dict[str, Any], purpose: str, ask: str, code_field: str = "totp_code"
) -> Any:
    """
    Ask a signed-in user to prove it is them before a sensitive change.

    Returns None when the password in ``current_password`` (and, with
    two-step sign-in on, the code in ``code_field``) is right, else the JSON
    answer to send: 403 with ``reauth_required`` and ``totp_required`` when
    something is missing or wrong, 429 when locked out, 503 when busy.
    A wrong password or code counts toward the lockout.
    """
    result = reauthenticate(
        data.get("current_password", ""),
        data.get(code_field) or None,
        get_client_ip(request),
        purpose,
        device_id=_trusted_device(),
    )
    if result.ok:
        return None
    flags = {"reauth_required": True, "totp_required": result.totp_required}
    if result.missing:
        return jsonify({"ok": False, **flags, "message": ask}), 403
    wrong = (
        "Wrong code. Nothing was saved."
        if result.code_wrong
        else "Wrong password. Nothing was saved."
    )
    return _auth_refusal(result, wrong, 403, **flags)


def _merge_settings(
    stored: dict[str, str], data: dict[str, Any], changed: list[str]
) -> tuple[dict[str, str], str | None]:
    """
    Overlay the submitted ``changed`` keys on the ``stored`` settings.

    Starting from the stored config preserves every key the page does not send
    (BIND_DB_PATH, BIND_COOKIE_SECURE, future additions) without enumerating
    them (ARCH-4). Returns the merged settings and None, or a problem message
    when a masked proxy password has no stored match.
    """
    merged = dict(stored)
    stored_proxies = [stored.get(key, "") for key in PROXY_KEYS]
    for key in changed:
        merged[key] = str(data[key]).strip()
        if key in PROXY_KEYS:
            # The page shows proxy passwords as ******** and sends that back.
            value, problem = unmask_proxies(merged[key], stored_proxies)
            if value is None:
                return merged, problem
            merged[key] = value
    return merged, None


def _settings_busy(error: ConfigLockError) -> Any:
    return jsonify({"ok": False, "message": str(error)}), 503


@app.route("/api/settings", methods=["POST"])
@requires_session_auth
def api_settings_post() -> Any:
    data = _json_fields("current_password", "totp_code")
    # UI-exposed keys: overlay submitted values (string-coerced and stripped)
    ui_keys = (
        "ABB_URL",
        "SCRAPE_INTERVAL",
        "BIND_PROXY",
        "BASE_URL",
        "CIRCUIT_BREAKER_THRESHOLD",
        "CIRCUIT_BREAKER_COOLDOWN",
        "BIND_PROXIES",
        "BIND_JOB_TIMEOUT",
        "BIND_IP_FILTER",
        "BIND_AUTH_ENABLED",
        "SCRAPING_ENABLED",
    )
    # Keys set on the container always win over the file, so writing them
    # would change nothing. Skip them and say so instead of pretending.
    pinned = set(live_config.pinned_keys())
    skipped = [key for key in ui_keys if key in data and key in pinned]
    changed = [key for key in ui_keys if key in data and key not in pinned]
    # A first merge checks the request before asking for the password. The
    # merge that is saved runs again under the settings lock below.
    new_config, problem = _merge_settings(config_manager.read_config(), data, changed)
    if problem is not None:
        return jsonify({"ok": False, "message": problem + " Nothing was saved."}), 400
    # Effective value before the change (container variable, file or default).
    was_on = {key: live_config.get_bool(key) for key in _PROTECTION_KEYS}
    now_on = {
        key: new_config.get(key, "true").strip().lower() != "false"
        for key in _PROTECTION_KEYS
        if key in changed
    }
    switching_off = [key for key, on in now_on.items() if was_on[key] and not on]
    if switching_off and is_setup_complete():
        refusal = _confirm_identity(
            data,
            "settings",
            "Enter your password (and your code, with two-step sign-in on) "
            "to turn off sign-in or the IP filter.",
        )
        if refusal is not None:
            return refusal
    if skipped and not changed:
        return jsonify(
            {
                "ok": True,
                "message": (
                    "Nothing was changed, because these are set on the container: "
                    + ", ".join(skipped)
                    + ". Change them in the container's variables, then recreate the container."
                ),
            }
        )
    # Read, merge and replace as one step under the settings lock, so a save in
    # another worker cannot start from the same old file and undo this one
    # (F-D23-1). The password check above stays outside the lock.
    try:
        with config_manager.locked():
            # A protection may have been enabled while this request was
            # waiting. Never apply a decision based on its old state.
            if any(was_on[key] != live_config.get_bool(key) for key in now_on):
                return jsonify(
                    {
                        "ok": False,
                        "message": "Protection settings changed. Reload Settings and try again.",
                    }
                ), 409
            new_config, problem = _merge_settings(config_manager.read_config(), data, changed)
            if problem is not None:
                return jsonify({"ok": False, "message": problem + " Nothing was saved."}), 400
            write_success, write_message = config_manager.write_config(new_config, changed)
    except ConfigLockError as e:
        return _settings_busy(e)
    if not write_success:
        return jsonify({"ok": False, "message": write_message}), 400
    for key, on in now_on.items():
        if on != was_on[key]:
            event = _PROTECTION_KEYS[key][1 if on else 0]
            name = str(load_credentials().get("username", "-"))
            log_security_event(event, name, get_client_ip(request))
    note = (
        " Not changed, because they are set on the container: " + ", ".join(skipped) + "."
        if skipped
        else ""
    )
    # Nothing is restarted: the web process reads scraping/auth/IP-filter
    # settings live, and the daemon picks up the interval and the scraper
    # settings on its next loop tick (sync_runtime_settings in src/bind.py).
    return jsonify(
        {
            "ok": True,
            "masked_proxies": {
                key: mask_proxies(new_config[key]) for key in PROXY_KEYS if key in changed
            },
            "message": (
                "Configuration saved. Changes apply within seconds; "
                "a scrape that is already running finishes with the old settings." + note
            ),
        }
    )


@app.route("/api/scraping/enable", methods=["POST"])
@requires_session_auth
def api_scraping_enable() -> Any:
    proxy_problem = live_config.proxy_problem()
    if proxy_problem is not None and live_config.problem() is None:
        return jsonify(
            {
                "ok": False,
                "message": f"{proxy_problem} BIND collects nothing until it is corrected or removed.",
            }
        ), 409
    # A value set on the container wins over the settings file, so writing
    # the file could not switch scraping on. Say so instead of claiming it.
    if (
        "SCRAPING_ENABLED" in live_config.pinned_keys()
        and not live_config.get_bool("SCRAPING_ENABLED")
        and live_config.problem() is None
    ):
        return jsonify(
            {
                "ok": False,
                "message": "Scraping is switched off by the container variable SCRAPING_ENABLED. "
                "Remove it from the container's variables, then recreate the container.",
            }
        ), 409
    # Read, merge and replace under the settings lock (see api_settings_post).
    try:
        with config_manager.locked():
            current = config_manager.read_config()
            if current["SCRAPING_ENABLED"] == "true":
                return jsonify({"ok": True, "message": "Scraping is already enabled."})
            current["SCRAPING_ENABLED"] = "true"
            write_success, write_message = config_manager.write_config(
                current, changed=("SCRAPING_ENABLED",)
            )
    except ConfigLockError as e:
        return _settings_busy(e)
    if not write_success:
        return jsonify({"ok": False, "message": write_message}), 400
    # The config write above is sufficient: the daemon reads SCRAPING_ENABLED
    # live and picks the change up within one loop tick (ARCH-2). No restart.
    # COMPAT(remove after vNEXT): a pre-live-config daemon only notices an
    # enable via this sentinel. The current daemon deletes it at startup and
    # ignores it at runtime, so the write is harmless to new daemons and
    # functional for old ones during the one-release upgrade window.
    enable_file = os.path.join(get_data_dir(), ".enable-scraping")
    try:
        pathlib.Path(enable_file).touch()
    except OSError as e:
        logger.warning("Could not write enable sentinel: %s", e)
    return jsonify(
        {"ok": True, "message": "Scraping enabled. The daemon will start within a few seconds."}
    )


@app.route("/api/settings/trackers", methods=["POST"])
@requires_session_auth
def api_settings_trackers() -> Any:
    data = _json_fields("trackers")
    trackers_text = data.get("trackers", "").strip()
    try:
        tracker_manager.set_trackers_from_text(trackers_text)
        return jsonify({"ok": True, "message": "Trackers updated successfully."})
    except Exception as e:
        return jsonify({"ok": False, "message": f"Failed to update trackers: {e}"}), 400


@app.route("/api/settings/password", methods=["POST"])
@requires_session_auth
def api_settings_password() -> Any:
    data = _json_fields("current_password", "new_password", "confirm_new_password", "totp_code")
    current_password = data.get("current_password", "")
    new_password = data.get("new_password", "")
    confirm_password = data.get("confirm_new_password", "")
    if new_password != confirm_password:
        return jsonify({"ok": False, "message": "New passwords do not match."}), 400
    success, message, status = change_password(
        current_password,
        new_password,
        ip=get_client_ip(request),
        device_id=_trusted_device(),
        totp_code=data.get("totp_code") or None,
    )
    if success:
        session.clear()
        return jsonify({"ok": True, "message": message})
    return jsonify(
        {"ok": False, "message": message, "totp_required": totp_enabled(load_credentials())}
    ), status


# =============================================================================
# JSON API — Two-step sign-in (auth required)
# =============================================================================

_TOTP_ON_MESSAGE = "Two-step sign-in is already on."
_TOTP_OFF_MESSAGE = "Two-step sign-in is off."


@app.route("/api/2fa/status")
@requires_session_auth
def api_2fa_status() -> Any:
    creds = load_credentials()
    return jsonify({"enabled": totp_enabled(creds), "backup_codes_left": backup_codes_left(creds)})


@app.route("/api/2fa/setup", methods=["POST"])
@requires_session_auth
def api_2fa_setup() -> Any:
    data = _json_fields("current_password")
    if not is_setup_complete():
        return jsonify({"ok": False, "message": "No account exists yet."}), 400
    if totp_enabled(load_credentials()):
        return jsonify({"ok": False, "message": _TOTP_ON_MESSAGE}), 409
    refusal = _confirm_identity(data, "2fa", "Enter your password to set up two-step sign-in.")
    if refusal is not None:
        return refusal
    started = begin_totp_setup()
    if started is None:
        return jsonify({"ok": False, "message": "Could not start the set-up. Try again."}), 409
    secret, uri = started
    return jsonify({"ok": True, "secret": secret, "otpauth_uri": uri})


@app.route("/api/2fa/enable", methods=["POST"])
@requires_session_auth
def api_2fa_enable() -> Any:
    data = _json_fields("code")
    if totp_enabled(load_credentials()):
        return jsonify({"ok": False, "message": _TOTP_ON_MESSAGE}), 409
    code = data.get("code", "")
    if not code:
        return jsonify({"ok": False, "message": CODE_NEEDED_MESSAGE}), 400
    client_ip = get_client_ip(request)
    # Every other session and remembered browser ends in the same write:
    # whoever got in with the password alone must now pass the second step.
    signed_in = _authenticated_session()
    result = verify_second_factor(
        code,
        client_ip,
        device_id=_trusted_device(),
        purpose="2fa_enable",
        enabling=True,
        keep_sid=session.get("sid") if signed_in else None,
    )
    if result.unavailable:
        message = "The set-up has expired or was not started. Start again."
        return jsonify({"ok": False, "message": message}), 400
    if not result.ok:
        return _auth_refusal(result, WRONG_CODE_MESSAGE, 400)
    if signed_in:
        session["binding"] = result.binding
    ended_sessions, forgotten_devices = result.ended
    log_security_event(
        "TOTP_ENABLED",
        _account_name(),
        client_ip,
        f"other_sessions_ended={ended_sessions} devices_forgotten={forgotten_devices}",
    )
    return jsonify(
        {
            "ok": True,
            "backup_codes": list(result.backup_codes),
            "message": "Two-step sign-in is on. Every other device was signed out. "
            "Keep the backup codes somewhere safe.",
        }
    )


@app.route("/api/2fa/disable", methods=["POST"])
@requires_session_auth
def api_2fa_disable() -> Any:
    data = _json_fields("current_password", "code")
    if not totp_enabled(load_credentials()):
        return jsonify({"ok": False, "message": _TOTP_OFF_MESSAGE}), 409
    refusal = _confirm_identity(
        data, "2fa", "Enter your password and a code to turn off two-step sign-in.", "code"
    )
    if refusal is not None:
        return refusal
    if not disable_totp():
        return jsonify({"ok": False, "message": "Could not save. Nothing was changed."}), 500
    log_security_event("TOTP_DISABLED", _account_name(), get_client_ip(request))
    return jsonify({"ok": True, "message": "Two-step sign-in is off."})


@app.route("/api/2fa/backup-codes", methods=["POST"])
@requires_session_auth
def api_2fa_backup_codes() -> Any:
    data = _json_fields("current_password", "code")
    if not totp_enabled(load_credentials()):
        return jsonify({"ok": False, "message": _TOTP_OFF_MESSAGE}), 409
    refusal = _confirm_identity(
        data, "2fa", "Enter your password and a code to get new backup codes.", "code"
    )
    if refusal is not None:
        return refusal
    codes = replace_backup_codes()
    if codes is None:
        return jsonify({"ok": False, "message": "Could not save. Nothing was changed."}), 500
    log_security_event("BACKUP_CODES_REPLACED", _account_name(), get_client_ip(request))
    return jsonify(
        {
            "ok": True,
            "backup_codes": codes,
            "message": "New backup codes. The old ones no longer work.",
        }
    )


# =============================================================================
# JSON API — Logs (auth required)
# =============================================================================


@app.route("/api/logs")
@requires_session_auth
def api_logs() -> Any:
    log_type = request.args.get("log", "security")
    if log_type == "daemon":
        filename = "bind.log"
        filepath = os.path.join(get_logs_dir(), filename)
    else:
        log_type = "security"
        filename = "security.log"
        filepath = get_security_log_path()

    MAX_LINES = 1000
    READ_WINDOW = 512 * 1024  # 512 KB tail window
    logs: list[str] = []
    if os.path.exists(filepath):
        try:
            with open(filepath, encoding="utf-8", errors="replace") as f:
                f.seek(0, 2)  # seek to end
                size = f.tell()
                offset = max(0, size - READ_WINDOW)
                f.seek(offset)
                raw = f.read()
                # When we seeked into the middle of a file, the first "line" is
                # likely a partial line — discard it.
                if offset > 0:
                    newline_pos = raw.find("\n")
                    if newline_pos != -1:
                        raw = raw[newline_pos + 1 :]
                all_lines = raw.splitlines()
                logs = [line.strip() for line in reversed(all_lines[-MAX_LINES:])]
        except Exception as e:
            logs = [f"Error reading log file: {e}"]
    else:
        logs = [f"Log file not found: {filepath}"]

    return jsonify(
        {
            "logs": logs,
            "current_log": log_type,
            "log_file": filename,
            "line_count": len(logs),
        }
    )


# =============================================================================
# JSON API — Manual scrape trigger (auth required)
# =============================================================================


@app.route("/api/trigger-scrape", methods=["POST"])
@requires_session_auth
def api_trigger_scrape() -> Any:
    # Switched off means no scrape at all, a manual one included.
    if not live_config.get_bool("SCRAPING_ENABLED"):
        return jsonify(
            {
                "ok": False,
                "message": "Scraping is switched off, so no scrape was started. "
                "Switch it on first.",
            }
        ), 409
    trigger_file = os.path.join(_data_dir, ".trigger")
    try:
        if os.path.exists(trigger_file):
            # A trigger older than 2× the scrape interval was left by a daemon
            # that never consumed it (dead or restarted) — replace it instead
            # of 409-blocking manual scrapes forever (ARCH-3).
            stale_after_s = 2 * live_config.get_int("SCRAPE_INTERVAL") * 60
            age_s = time.time() - os.path.getmtime(trigger_file)
            if age_s <= stale_after_s:
                return jsonify({"ok": False, "message": "A trigger is already pending."}), 409
            pathlib.Path(trigger_file).touch()
            return jsonify(
                {
                    "ok": True,
                    "message": "Stale trigger from a previous daemon replaced — "
                    "scrape job triggered.",
                }
            )
        pathlib.Path(trigger_file).touch()
        return jsonify({"ok": True, "message": "Scrape job triggered — results in ~60s."})
    except OSError as e:
        return jsonify({"ok": False, "message": f"Could not write trigger file: {e}"}), 500


# =============================================================================
# SPA catch-all — must be last
# =============================================================================


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def spa_index(path: str) -> Any:
    spa_html = os.path.join(_SPA_DIST, "index.html")
    if os.path.isfile(spa_html):
        return send_from_directory(_SPA_DIST, "index.html")
    return (
        "Frontend not built. Run: cd frontend && npm run build",
        503,
        {"Content-Type": "text/plain"},
    )
