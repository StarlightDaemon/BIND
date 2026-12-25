"""
BIND Configuration Manager
Handles reading/writing config.env.

Every change to config.env is one read, merge and replace under the settings
lock (``ConfigManager.locked``), so two saves in different worker processes
or threads cannot both start from the same old file and drop each other's
changes.
"""

import fcntl
import ipaddress
import logging
import os
import re
import tempfile
import threading
import time
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any

from src.proxy_mask import PROXY_KEYS, mask_proxies

logger = logging.getLogger("ConfigManager")


class ConfigLockError(RuntimeError):
    """The settings lock could not be taken, so nothing was saved."""


class ConfigUnreadable(RuntimeError):
    """config.env exists, but what it says is unknown. The message never quotes it."""


# Anything a settings file cannot contain; a tab is harmless.
_CONTROL_CHARACTER = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")

_ON_WORDS = frozenset(("true", "yes", "on", "1"))
_OFF_WORDS = frozenset(("false", "no", "off", "0"))


def scraping_word(value: str) -> bool | None:
    """True or False for the usual on and off words, None for anything else."""
    word = value.strip().strip("'\"").strip().lower()
    if word in _ON_WORDS:
        return True
    return False if word in _OFF_WORDS else None


def scraping_on(value: str) -> bool:
    """What a SCRAPING_ENABLED value means: blank is the default, an unknown word is off.

    Only this switch takes more words than ``true`` and ``false``. Reading
    them for sign-in or the IP filter as well would switch protection off in
    installations where such a word has had no effect so far.
    """
    if not value.strip():
        value = ConfigManager.DEFAULTS["SCRAPING_ENABLED"]
    return scraping_word(value) is True


_PROXY_SCHEMES = ("http", "https", "socks4", "socks4a", "socks5", "socks5h")
_PROXY_HOST = re.compile(
    r"""(?:\[[0-9A-Fa-f:.%]+\]|[^\s:/?#\[\]"'<>\\]+)(?::[0-9]{1,5})?(?:/\S*)?"""
)


def _split_proxies(value: str) -> tuple[list[str], int]:
    """The entries of a proxy setting that can name a proxy, and how many cannot.

    Judged by form alone, and wider than what the Settings page saves: without
    a scheme, or with ``socks5h``, a proxy works as well.
    """
    entries = [entry.strip() for entry in value.split(",") if entry.strip()]
    usable = []
    for entry in entries:
        scheme, separator, rest = entry.rpartition("://")
        if separator and scheme.lower() not in _PROXY_SCHEMES:
            continue
        if _PROXY_HOST.fullmatch(rest.rpartition("@")[2]):
            usable.append(entry)
    return usable, len(entries) - len(usable)


# What each settings file was last reported for, so that the several readers in
# one process write one line per problem, not one each.
_reported: dict[str, str] = {}
_reported_lock = threading.Lock()


def _report(path: str, problem: str | None) -> None:
    """Log a new problem with the settings file at ``path``, or its end, once."""
    with _reported_lock:
        if _reported.get(path) == problem:
            return
        if problem is None:
            del _reported[path]
        else:
            _reported[path] = problem
    if problem is None:
        logger.warning("The settings file %s can be read again.", path)
    else:
        logger.error(
            "%s. Until then BIND collects nothing, saves no settings and lets in no "
            "address that it did not already know as allowed.",
            problem,
        )


# Lock files held by the current thread. Taking the lock again in the same
# thread (write_config inside locked()) must not wait on itself: flock treats
# each open file separately, even within one process.
_held_locks = threading.local()


def _held_lock_paths() -> set[str]:
    paths: set[str] | None = getattr(_held_locks, "paths", None)
    if paths is None:
        paths = set()
        _held_locks.paths = paths
    return paths


class ConfigManager:
    """Manages BIND configuration via config.env file."""

    # Default configuration values
    DEFAULTS = {
        "ABB_URL": "http://audiobookbay.lu",
        "SCRAPE_INTERVAL": "60",
        "BIND_PROXY": "",
        "BASE_URL": "",
        "CIRCUIT_BREAKER_THRESHOLD": "3",
        "CIRCUIT_BREAKER_COOLDOWN": "300",
        "BIND_DB_PATH": "data/bind.db",
        "BIND_PROXIES": "",
        "BIND_JOB_TIMEOUT": "3600",
        "BIND_IP_FILTER": "true",
        "BIND_AUTH_ENABLED": "true",
        "SCRAPING_ENABLED": "true",
        "BIND_COOKIE_SECURE": "false",
    }

    # Validation rules: (min, max) for integers, 'url' for URLs, 'proxy' for proxy URLs
    VALIDATORS = {
        "ABB_URL": "url",
        "SCRAPE_INTERVAL": (15, 1440),
        "BIND_PROXY": "proxy",
        "BASE_URL": "url_optional",
        "CIRCUIT_BREAKER_THRESHOLD": (1, 10),
        "CIRCUIT_BREAKER_COOLDOWN": (60, 3600),
        "BIND_PROXIES": "proxy_list",
        "BIND_JOB_TIMEOUT": (60, 86400),
        "BIND_IP_FILTER": "boolean",
        "BIND_AUTH_ENABLED": "boolean",
        "SCRAPING_ENABLED": "on_off",
        "BIND_COOKIE_SECURE": "boolean",
        "BIND_ALLOWED_IPS": "cidr_list",
        "BIND_TRUSTED_PROXIES": "cidr_list",
    }

    def __init__(self, config_path: str | None = None):
        """
        Initialize ConfigManager.

        Args:
            config_path: Path to config.env file. Defaults to the folder that
                         holds the database (``/app/data`` in the image), or
                         ./config.env if running from a checkout.
        """
        if config_path:
            self.config_path = config_path
        elif os.environ.get("BIND_DB_PATH"):
            # Container: derive config dir from the DB path (e.g. /app/data/bind.db → /app/data/config.env)
            data_dir = os.path.dirname(os.environ["BIND_DB_PATH"])
            self.config_path = os.path.join(data_dir, "config.env")
        else:
            # Local development fallback
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            self.config_path = os.path.join(base_dir, "config.env")

    # Admin-managed keys: honoured from config.env but deliberately absent from
    # DEFAULTS, so the Settings UI neither shows nor rewrites them (a UI save
    # preserves their on-disk values). See LiveConfig.get_admin().
    ADMIN_KEYS = ("BIND_ALLOWED_IPS", "BIND_TRUSTED_PROXIES")

    # How long a save waits for another save to finish, and how often it looks.
    LOCK_TIMEOUT_SECONDS = 10.0
    LOCK_POLL_SECONDS = 0.05

    @property
    def lock_path(self) -> str:
        """The settings lock file. config.env itself is replaced on every save,
        so it cannot carry a lock; this file beside it is never replaced."""
        return self.config_path + ".lock"

    @contextmanager
    def locked(self, timeout: float | None = None) -> Iterator[None]:
        """Hold the settings lock for a complete read, merge and replace.

        The lock is an exclusive ``flock`` on :attr:`lock_path`, so it holds
        across processes (gunicorn workers) and threads. Taking it again in the
        thread that already holds it does nothing, so ``write_config`` can run
        inside this block.

        Raises:
            ConfigLockError: another save still holds the lock after
                ``timeout`` seconds (default ``LOCK_TIMEOUT_SECONDS``), or the
                lock file cannot be opened or locked.
        """
        key = os.path.abspath(self.lock_path)
        held = _held_lock_paths()
        if key in held:
            yield
            return
        try:
            # An exclusive lock on a network folder (NFS) needs a file opened
            # for writing. On a local disk reading is enough, which still
            # works when the lock file belongs to another user.
            try:
                fd = os.open(key, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
            except PermissionError:
                fd = os.open(key, os.O_RDONLY | os.O_CLOEXEC)
        except OSError as e:
            raise ConfigLockError(
                f"Could not open the settings lock file: {e}. Nothing was saved."
            ) from e
        try:
            wait = self.LOCK_TIMEOUT_SECONDS if timeout is None else timeout
            deadline = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ConfigLockError(
                            "Another settings change is still being saved. "
                            "Nothing was saved. Try again in a moment."
                        ) from None
                    self._wait_for_lock()
                except OSError as e:
                    raise ConfigLockError(
                        f"Could not lock the settings file: {e}. The data folder's "
                        "file system may not support file locks. Nothing was saved."
                    ) from e
            held.add(key)
            try:
                yield
            finally:
                held.discard(key)
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _wait_for_lock(self) -> None:
        """Pause between attempts to take a busy settings lock."""
        time.sleep(self.LOCK_POLL_SECONDS)

    def load(self) -> dict[str, str]:
        """
        Every ``KEY=value`` line of config.env as written, known key or not.

        A missing file is empty: that is a new installation. The file is
        replaced in one step on every save, so reading it needs no lock.

        Raises:
            ConfigUnreadable: the file exists but cannot be read, or it holds
                something no editor and no save of BIND leaves there. What it
                said is then unknown, which is not the same as the defaults.
        """
        try:
            with open(self.config_path, "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            if os.path.islink(self.config_path):
                raise self._unreadable("it is a link to a file that does not exist") from None
            return {}
        except OSError as e:
            raise self._unreadable(e.strerror or str(e)) from e
        if not raw:
            raise self._unreadable("it is empty")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            bad = raw.count(b"\n", 0, e.start) + 1
            raise self._unreadable(f"line {bad} is not valid UTF-8 text") from None
        found: dict[str, str] = {}
        for number, line in enumerate(text.split("\n"), start=1):
            if _CONTROL_CHARACTER.search(line.rstrip("\r")):
                raise self._unreadable(f"line {number} contains control characters")
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                found[key.strip()] = value.strip()
        return found

    def _unreadable(self, reason: str) -> ConfigUnreadable:
        return ConfigUnreadable(
            f"The settings file {self.config_path} cannot be read: {reason}. "
            "Repair it or restore it from a backup"
        )

    def read_config(self) -> dict[str, str]:
        """
        Read configuration from config.env file.

        Returns:
            Dict of configuration values with defaults for missing keys.
            SCRAPING_ENABLED is always ``true`` or ``false``, whichever word
            the file uses.

        Raises:
            ConfigUnreadable: see :meth:`load`.
        """
        return self.managed_values(self.load())

    @classmethod
    def managed_values(cls, found: dict[str, str]) -> dict[str, str]:
        """The managed keys of a loaded file, with defaults for missing ones."""
        config = {key: found.get(key, default) for key, default in cls.DEFAULTS.items()}
        config["SCRAPING_ENABLED"] = "true" if scraping_on(config["SCRAPING_ENABLED"]) else "false"
        return config

    def read_admin_config(self) -> dict[str, str]:
        """Return the admin-managed keys (ADMIN_KEYS) present in config.env."""
        found = self.load()
        return {key: found[key] for key in self.ADMIN_KEYS if key in found}

    def invalid_settings(self) -> dict[str, str]:
        """The settings in config.env that the Settings page would refuse, and why.

        SCRAPING_ENABLED is left out: an unknown word means off. No message
        quotes a proxy, which can hold a password.

        Raises:
            ConfigUnreadable: see :meth:`load`.
        """
        problems: dict[str, str] = {}
        for key, value in self.load().items():
            if key == "SCRAPING_ENABLED":
                continue
            problem = self._problem_with(key, value)
            if problem is not None:
                if key in PROXY_KEYS:
                    problem = (
                        f"{key} must be a valid, unquoted proxy URL (http/https/socks4/socks5)."
                    )
                problems[key] = problem
        return problems

    def _problem_with(self, key: str, value: Any) -> str | None:
        """Why ``value`` cannot be saved for ``key``, or None when it can."""
        # The file is parsed one KEY=value assignment per line: no quoting, no continuations.
        if (
            not isinstance(value, str)
            or not all(ch.isprintable() for ch in value)
            or value.rstrip().endswith("\\")
            or value.lstrip().startswith(("'", '"'))
        ):
            return f"{key} must be a single, unquoted configuration value."
        is_valid, error = self._validate(key, value)
        return None if is_valid else error

    def write_config(
        self, settings: dict[str, str], changed: Collection[str] | None = None
    ) -> tuple[bool, str]:
        """
        Write configuration to config.env file.

        Takes the settings lock (see :meth:`locked`). A caller that read the
        current values to merge into ``settings`` must hold the lock around
        that read and this call, or a concurrent save can be lost.

        Args:
            settings: Dict of configuration values to save.
            changed: The keys that the caller changes, when the others in
                ``settings`` come from the file. Only these are checked, so an
                old invalid value does not block an unrelated change; it stays
                in the file as it is. Without it every value is checked.

        Returns:
            Tuple of (success: bool, message: str)
        """
        # Validate first: nothing is saved when one value is wrong.
        for key, value in settings.items():
            if changed is None or key in changed:
                problem = self._problem_with(key, value)
                if problem is not None:
                    return False, problem

        try:
            with self.locked():
                return self._write_locked(settings)
        except ConfigLockError as e:
            return False, str(e)

    def _write_locked(self, settings: dict[str, str]) -> tuple[bool, str]:
        """Merge ``settings`` with the preserved keys and replace config.env.

        The caller holds the settings lock.
        """
        # Collect any admin-managed keys that exist in the file but are not in DEFAULTS
        try:
            found = self.load()
        except ConfigUnreadable as e:
            return False, str(e)
        preserved = {key: value for key, value in found.items() if key not in self.DEFAULTS}

        # Build config file content
        lines = [
            "# BIND Configuration",
            "# Generated by Web UI - Edit via http://YOUR-IP:5050/settings",
            "# Or edit this file by hand: most changes apply within seconds",
            "",
        ]

        for key in self.DEFAULTS:
            value = settings.get(key, self.DEFAULTS[key])
            if key == "SCRAPING_ENABLED":
                # Written the one way that older versions understand as well.
                value = "true" if scraping_on(value) else "false"
            lines.append(f"{key}={value}")

        if preserved:
            lines.append("")
            lines.append("# Admin-managed settings (not editable via UI)")
            for key, value in preserved.items():
                lines.append(f"{key}={value}")

        content = "\n".join(lines) + "\n"

        config_dir = os.path.dirname(self.config_path) or "."
        tmp_path: str | None = None
        try:
            fd, tmp_path = tempfile.mkstemp(dir=config_dir, prefix=".config_tmp_")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.config_path)
            tmp_path = None  # replacement succeeded; no cleanup needed
            return True, "Configuration saved successfully."
        except OSError as e:
            return False, f"Failed to write config: {e}"
        finally:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def _validate(self, key: str, value: str) -> tuple[bool, str]:
        """
        Validate a configuration value.

        Returns:
            Tuple of (is_valid: bool, error_message: str)
        """
        validator = self.VALIDATORS.get(key)

        if validator is None:
            return True, ""

        # Integer range validation
        if isinstance(validator, tuple):
            min_val, max_val = validator
            try:
                int_val = int(value)
                if int_val < min_val or int_val > max_val:
                    return False, f"{key} must be between {min_val} and {max_val}."
            except ValueError:
                return False, f"{key} must be a valid integer."
            return True, ""

        # URL validation
        if validator == "url":
            if not value:
                return False, f"{key} cannot be empty."
            if not re.match(r"^https?://", value):
                return False, f"{key} must be a valid HTTP/HTTPS URL."
            return True, ""

        # Optional URL validation
        if validator == "url_optional":
            if value and not re.match(r"^https?://", value):
                return False, f"{key} must be a valid HTTP/HTTPS URL or empty."
            return True, ""

        # Proxy validation (http, https, socks4, socks5)
        if validator == "proxy":
            if value and not re.match(r"^(https?|socks[45])://", value):
                return (
                    False,
                    f"{key} must be a valid proxy URL (http/https/socks4/socks5) or empty.",
                )
            return True, ""

        if validator == "boolean":
            if value.lower() not in ("true", "false"):
                return False, f"{key} must be 'true' or 'false'."
            return True, ""

        if validator == "on_off":
            if value.strip() and scraping_word(value) is None:
                return False, f"{key} must be on or off (true/false, yes/no and 1/0 work too)."
            return True, ""

        if validator == "proxy_list":
            if not value:
                return True, ""
            for entry in value.split(","):
                entry = entry.strip()
                if entry and not re.match(r"^(https?|socks[45])://", entry):
                    # Never echo a proxy password: the message reaches the page.
                    return (
                        False,
                        f"{key}: '{mask_proxies(entry)}' is not a valid proxy URL "
                        "(http/https/socks4/socks5).",
                    )
            return True, ""

        if validator == "cidr_list":
            if not value:
                return True, ""
            for entry in value.split(","):
                entry = entry.strip()
                if not entry:
                    continue
                try:
                    ipaddress.ip_network(entry, strict=False)
                except ValueError:
                    return (
                        False,
                        f"{key}: '{entry}' is not a valid CIDR/IP network.",
                    )
            return True, ""

        return True, ""


# Sentinel distinguishing "never parsed" from "file missing" in LiveConfig.
_UNREAD = object()

# Who gets in while the saved address list is unknown: the container itself.
_ONLY_THIS_MACHINE = "127.0.0.0/8,::1/128"


@dataclass(frozen=True)
class _Known:
    """What one look at config.env found out."""

    values: dict[str, str]
    admin: dict[str, str]
    # Why the file cannot be read now; the values are then the last known ones.
    problem: str | None = None


class LiveConfig:
    """Live, cached view of ``config.env`` with process-environment precedence.

    Single source of truth for the managed keys (those in
    ``ConfigManager.DEFAULTS``). Effective precedence, highest first:

    1. **Process-start environment** — managed keys present in ``os.environ``
       when this instance is constructed are snapshotted (key *and* value) and
       win permanently. This preserves the operator contract: a variable
       set on the container (``docker run -e`` or Compose ``environment:``)
       is pinned for the life of the process and cannot be overridden from the
       Settings UI.
    2. **config.env** — re-parsed only when the file's signature (times, size
       and inode) changes; the file is stat'd on every call (one syscall).
    3. **``ConfigManager.DEFAULTS``**.

    **A file that cannot be read** (see ``ConfigManager.load``) is not the same
    as a missing one. The last values read stay in effect, or the defaults when
    there are none, except that SCRAPING_ENABLED is off whatever the
    environment says, and that without a last known list BIND_ALLOWED_IPS
    admits only this machine. The file is tried again on every call, so a
    repair takes effect at once.

    There is deliberately *no* fallback to ``os.environ`` at call time:
    ``src/bind.py`` and ``src/rss_server.py`` no longer seed config.env into
    ``os.environ``, and values that merely originated from the config file
    must not shadow later file edits (SEC-2 / ARCH-2).
    """

    def __init__(self, config_path: str | None = None, env: dict[str, str] | None = None):
        """
        Args:
            config_path: Path to config.env (defaults to ConfigManager's
                resolution). Tests inject a ``tmp_path`` location here.
            env: Environment mapping to snapshot instead of ``os.environ``
                (tests inject ``{}`` to simulate "no operator-pinned vars").
        """
        self._manager = ConfigManager(config_path)
        source: dict[str, str] = dict(os.environ) if env is None else env
        # Public on purpose: tests may monkeypatch.setitem()/delitem() entries
        # to simulate operator-pinned environment variables.
        # An empty variable counts as not set: NAS template systems pass every
        # field of a template, blank ones included, as ``NAME=``.
        self.env_snapshot: dict[str, str] = {
            key: source[key] for key in ConfigManager.DEFAULTS if source.get(key, "").strip()
        }
        self._lock = threading.Lock()
        self._cache_sig: Any = _UNREAD
        self._known = _Known(dict(ConfigManager.DEFAULTS), {"BIND_ALLOWED_IPS": _ONLY_THIS_MACHINE})
        self._unknown_words: set[str] = set()

    @property
    def config_path(self) -> str:
        return self._manager.config_path

    def get(self, key: str) -> str:
        """Return the effective value for a managed key (see class docstring).

        SCRAPING_ENABLED is always ``true`` or ``false``, whichever word was used,
        and ``false`` while the file cannot be read.
        """
        if key == "SCRAPING_ENABLED":
            return "true" if self._scraping_on() else "false"
        if key in self.env_snapshot:
            return self.env_snapshot[key]
        return self._look().values.get(key, ConfigManager.DEFAULTS.get(key, ""))

    def problem(self) -> str | None:
        """Why config.env cannot be read now, or None when it can (or is missing)."""
        return self._look().problem

    def proxy_setting(self) -> tuple[str, str]:
        """The proxy setting in effect, as (key, value). The list takes precedence."""
        for key in ("BIND_PROXIES", "BIND_PROXY"):
            value = self.get(key)
            if value.strip():
                return key, value
        return "BIND_PROXY", ""

    def usable_proxies(self) -> list[str]:
        """The proxies to use. An entry that cannot name a proxy is left out."""
        return _split_proxies(self.proxy_setting()[1])[0]

    def proxy_problem(self) -> str | None:
        """What is wrong with the proxy setting in effect, or None.

        It never stops collection: the source is contacted directly first
        anyway. The message goes to the log and the Settings page and never
        quotes the value, which can hold a password.
        """
        key, value = self.proxy_setting()
        usable, unusable = _split_proxies(value)
        if not value or (usable and not unusable):
            return None
        place = "set on the container" if key in self.env_snapshot else "in config.env"
        what, effect = "is not a valid proxy URL", "BIND collects without the proxy."
        if usable:
            what = "has an entry that is not a valid proxy URL"
            effect = "BIND collects with the other entries only."
        return (
            f"{key} ({place}) {what} (http/https/socks4/socks5, without quotes). {effect} "
            "A proxy does not hide your address anyway: BIND contacts the source directly first."
        )

    def _scraping_on(self) -> bool:
        if self._look().problem is not None:
            return False
        pinned = self.env_snapshot.get("SCRAPING_ENABLED")
        if pinned is None:
            return self._look().values["SCRAPING_ENABLED"] == "true"
        self._report_unknown_word(pinned, "the container variable")
        return scraping_on(pinned)

    def _report_unknown_word(self, value: str, where: str) -> None:
        if value.strip() and scraping_word(value) is None and value not in self._unknown_words:
            self._unknown_words.add(value)
            logger.warning(
                "%s SCRAPING_ENABLED is %.40r, which is neither on nor off, so collection "
                "stays off. Use true or false.",
                where[0].upper() + where[1:],
                value,
            )

    def pinned_keys(self) -> list[str]:
        """Sorted managed keys pinned by a non-blank process-start variable.

        Their effective value comes from the environment and cannot be changed
        from the Settings page; changing one means changing the container's
        variables and recreating the container.
        """
        return sorted(self.env_snapshot)

    def get_bool(self, key: str) -> bool:
        """True unless the effective value is the string ``"false"``.

        Matches the historical ``os.getenv(key, "true").lower() != "false"``
        semantics of BIND_AUTH_ENABLED and BIND_IP_FILTER. SCRAPING_ENABLED
        knows more words (see :func:`scraping_on`).
        """
        return self.get(key).strip().lower() != "false"

    def get_int(self, key: str) -> int:
        """Effective value as int, falling back to the default on garbage."""
        try:
            return int(self.get(key))
        except (TypeError, ValueError):
            default = ConfigManager.DEFAULTS[key]
            logger.warning("Invalid integer for %s — using default %s", key, default)
            return int(default)

    def get_admin(self, key: str) -> str:
        """Effective value of an admin-managed key (``ConfigManager.ADMIN_KEYS``).

        Precedence, highest first:

        1. **Process environment**, read at call time (a non-empty value set by
           ``docker run -e``, Compose ``environment:`` or the shell).
        2. **config.env** in the data folder (a non-empty value), re-read when
           the file changes. Nothing seeds config.env into ``os.environ``, so the
           environment only ever holds operator-set values.
        3. ``""`` — the caller applies its built-in default.

        The Settings UI cannot change these keys: they are not in DEFAULTS, and
        a UI save preserves their on-disk values.
        """
        env_value = os.environ.get(key, "")
        if env_value.strip():
            return env_value
        return self._look().admin.get(key, "").strip()

    def _look(self) -> _Known:
        """What config.env says, read again when it changed or was unreadable."""
        try:
            st = os.stat(self._manager.config_path)
            sig: Any = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
        except OSError as e:
            sig = e.errno
        with self._lock:
            if sig == self._cache_sig and self._known.problem is None:
                return self._known
            self._cache_sig = sig
            try:
                found = self._manager.load()
            except ConfigUnreadable as e:
                self._known = replace(self._known, problem=str(e))
            else:
                self._report_unknown_word(found.get("SCRAPING_ENABLED", ""), "in config.env,")
                admin = {key: found.get(key, "") for key in ConfigManager.ADMIN_KEYS}
                self._known = _Known(ConfigManager.managed_values(found), admin)
            _report(os.path.abspath(self._manager.config_path), self._known.problem)
            return self._known
