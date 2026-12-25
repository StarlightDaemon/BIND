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
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from src.proxy_mask import mask_proxies

logger = logging.getLogger("ConfigManager")


class ConfigLockError(RuntimeError):
    """The settings lock could not be taken, so nothing was saved."""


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
        "SCRAPING_ENABLED": "boolean",
        "BIND_COOKIE_SECURE": "boolean",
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

    def read_config(self) -> dict[str, str]:
        """
        Read configuration from config.env file.

        Returns:
            Dict of configuration values with defaults for missing keys.
        """
        return self._read_file(self.DEFAULTS.copy(), self.DEFAULTS)

    def read_admin_config(self) -> dict[str, str]:
        """Return the admin-managed keys (ADMIN_KEYS) present in config.env."""
        return self._read_file({}, self.ADMIN_KEYS)

    def _read_file(self, config: dict[str, str], keys: Any) -> dict[str, str]:
        """Parse KEY=VALUE lines of config.env into ``config`` for ``keys``."""
        if not os.path.exists(self.config_path):
            return config

        try:
            with open(self.config_path, encoding="utf-8") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_SH)
                try:
                    for line in f:
                        line = line.strip()
                        # Skip comments and empty lines
                        if not line or line.startswith("#"):
                            continue
                        # Parse KEY=VALUE
                        if "=" in line:
                            key, value = line.split("=", 1)
                            key = key.strip()
                            value = value.strip()
                            if key in keys:
                                config[key] = value
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError as e:
            print(f"Warning: Could not read config file: {e}")

        return config

    def write_config(self, settings: dict[str, str]) -> tuple[bool, str]:
        """
        Write configuration to config.env file.

        Takes the settings lock (see :meth:`locked`). A caller that read the
        current values to merge into ``settings`` must hold the lock around
        that read and this call, or a concurrent save can be lost.

        Args:
            settings: Dict of configuration values to save.

        Returns:
            Tuple of (success: bool, message: str)
        """
        # Validate all settings first
        for key, value in settings.items():
            # The file is parsed one KEY=value assignment per line: no quoting, no continuations.
            if (
                not isinstance(value, str)
                or not all(ch.isprintable() for ch in value)
                or value.rstrip().endswith("\\")
                or value.lstrip().startswith(("'", '"'))
            ):
                return False, f"{key} must be a single, unquoted configuration value."
            if key in self.VALIDATORS:
                is_valid, error = self._validate(key, value)
                if not is_valid:
                    return False, error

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
        preserved: dict[str, str] = {}
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if "=" in line:
                            k, v = line.split("=", 1)
                            k = k.strip()
                            if k not in self.DEFAULTS:
                                preserved[k] = v.strip()
            except OSError as e:
                return False, f"Failed to read existing config: {e}"

        # Build config file content
        lines = [
            "# BIND Configuration",
            "# Generated by Web UI - Edit via http://YOUR-IP:5050/settings",
            "# Or edit this file by hand: most changes apply within seconds",
            "",
        ]

        for key in self.DEFAULTS:
            value = settings.get(key, self.DEFAULTS[key])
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
    2. **config.env** — re-parsed only when the file's ``(mtime_ns, size)``
       signature changes; the file is stat'd on every call (one syscall).
    3. **``ConfigManager.DEFAULTS``**.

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
        self._cache: dict[str, str] = dict(ConfigManager.DEFAULTS)
        self._admin_cache: dict[str, str] = {}

    @property
    def config_path(self) -> str:
        return self._manager.config_path

    def get(self, key: str) -> str:
        """Return the effective value for a managed key (see class docstring)."""
        if key in self.env_snapshot:
            return self.env_snapshot[key]
        return self._file_config().get(key, ConfigManager.DEFAULTS.get(key, ""))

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
        semantics of SCRAPING_ENABLED / BIND_AUTH_ENABLED / BIND_IP_FILTER.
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
        self._file_config()
        return self._admin_cache.get(key, "").strip()

    def _file_config(self) -> dict[str, str]:
        """Parsed config.env merged over DEFAULTS, re-read on file change."""
        try:
            st = os.stat(self._manager.config_path)
            sig: Any = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        with self._lock:
            if sig != self._cache_sig:
                self._cache = self._manager.read_config()
                self._admin_cache = self._manager.read_admin_config()
                self._cache_sig = sig
            return self._cache
