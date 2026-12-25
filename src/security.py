"""
BIND Security Module
IP allowlist, sign-in (passwords, sessions, trusted devices, two-step sign-in)
and first-time setup for the web UI.
Credentials storage with failed login protection and audit logging.
"""

import errno
import fcntl
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from threading import BoundedSemaphore, Lock
from typing import Any, cast

from argon2 import PasswordHasher
from argon2 import Type as Argon2Type
from argon2.exceptions import InvalidHashError, VerificationError
from flask import Flask, Response, request
from pyotp import TOTP
from pyotp import random_base32 as _random_base32
from pyotp.exceptions import OTPVerificationError
from werkzeug.security import check_password_hash, generate_password_hash

from src.config_manager import LiveConfig

# Live view of config.env (SEC-2). security.py must not import rss_server, so
# it owns its own instance; both read the same file. BIND_IP_FILTER and
# BIND_AUTH_ENABLED are read through it per request.
live_config = LiveConfig()

# =============================================================================
# Constants
# =============================================================================

CREDENTIALS_VERSION = 4
# Copy of a pre-version-4 credentials file, kept for going back to an older image.
PRE_V4_SUFFIX = ".pre-v4"
# Rules for a new password (setup, password change, admin reset). There is no
# rule about numbers or symbols: length and "not a known common password" do
# more for security and are easier to follow.
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 256
COMMON_PASSWORDS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "common_passwords.txt"
)
# Longest password that is checked at all. Anything longer is a wrong password
# without being hashed, so a huge body cannot buy expensive hashing work.
PASSWORD_CHECK_MAX_LENGTH = 1024
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_DURATION_MINUTES = 15
# A distributed attack spread across many source IPs would never trip any single
# per-IP counter. The global counter is kept as a ceiling: once total failures
# across all IPs reach this many, the account locks globally regardless of source.
GLOBAL_LOCKOUT_MULTIPLIER = 5
GLOBAL_MAX_FAILED_ATTEMPTS = MAX_FAILED_ATTEMPTS * GLOBAL_LOCKOUT_MULTIPLIER  # 25
# After the admin command clears the lockouts (``unlock``, ``reset-password``)
# the account-wide ceiling is suspended this long, so an attacker who keeps
# guessing from many addresses cannot lock the owner out again within seconds.
# The per-address and per-device limits still apply to everyone meanwhile.
GLOBAL_LOCK_SUSPEND_MINUTES = 15
# (event, address) → monotonic time of the last line written for it. Events any
# visitor can cause (IP_BLOCKED, ORIGIN_REJECTED, CSRF_FAILED) are written at
# most once a minute per address and type, so nobody can flood security.log
# and push real events out of it.
_IP_BLOCKED_LAST_LOG: dict[tuple[str, str], float] = {}
_IP_BLOCKED_RATE_LIMIT_SECS = 60.0
_IP_BLOCKED_CACHE_LIMIT = 4096
_IP_BLOCKED_CACHE_LOCK = Lock()
# One-time warning state for a proxy that is in front of BIND but not trusted.
_PROXY_WARNING_LOCK = Lock()
_proxy_warning_logged = False
# One-time error state for an account file that cannot be written.
_NOT_WRITABLE_LOCK = Lock()
_not_writable_logged = False
# What could not be saved and why → monotonic time of the last line about it.
# Every request may try again, so the same line comes at most once a minute.
_unsaved_logged: dict[tuple[str, str], float] = {}
_UNSAVED_LOG_SECONDS = 60.0

BUSY_MESSAGE = "Busy, try again in a moment."
CODE_NEEDED_MESSAGE = "Enter the code from your authenticator app, or a backup code."
WRONG_CODE_MESSAGE = "The code is wrong. Check that your phone's clock is right and try again."

# security.log keeps the newest SECURITY_LOG_MAX_LINES lines. It is trimmed
# only once it grows past SECURITY_LOG_TRIM_BYTES, down to at most
# SECURITY_LOG_KEEP_BYTES, so a normal event costs one append and no read.
SECURITY_LOG_MAX_LINES = 10_000
SECURITY_LOG_TRIM_BYTES = 2 * 1024 * 1024
SECURITY_LOG_KEEP_BYTES = 1536 * 1024

# Security logger
security_logger = logging.getLogger("BIND.security")


# =============================================================================
# File Paths
# =============================================================================


def get_base_dir() -> str:
    """Get BIND base directory: the folder that holds ``src/`` (``/app`` in the image)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _owner_for(path: str) -> tuple[int, int] | None:
    """
    The owner a replaced or new file at ``path`` must keep, when running as root.

    The admin command runs as root inside the container (``docker exec``); a
    file it writes must stay readable by the user the app runs as. That is the
    owner of the existing file, else of its folder. None when not root.
    """
    if os.geteuid() != 0:
        return None
    for candidate in (path, os.path.dirname(path) or "."):
        try:
            st = os.stat(candidate)
        except OSError:
            continue
        return st.st_uid, st.st_gid
    return None


def _keep_owner(fd: int, owner: tuple[int, int] | None) -> None:
    if owner is not None:
        st = os.fstat(fd)
        if (st.st_uid, st.st_gid) != owner:
            os.fchown(fd, *owner)


def _make_dir(path: str) -> None:
    """
    Create a folder that is missing; as root, give it the owner of its parent.

    The admin command runs as root inside the container (``docker exec``); a
    folder it creates must stay writable by the user the app runs as.
    """
    if os.path.isdir(path):
        return
    os.makedirs(path, exist_ok=True)
    owner = _owner_for(os.path.dirname(os.path.abspath(path)))
    if owner is not None:
        try:
            st = os.stat(path)
            if (st.st_uid, st.st_gid) != owner:
                os.chown(path, *owner)
        except OSError:
            pass


def get_data_dir() -> str:
    """Get writable data directory (credentials, database)."""
    path = os.path.join(get_base_dir(), "data")
    _make_dir(path)
    return path


def get_logs_dir() -> str:
    """Get writable logs directory (``BIND_LOG_DIR``, else ``logs/`` beside ``src/``)."""
    path = os.environ.get("BIND_LOG_DIR") or os.path.join(get_base_dir(), "logs")
    _make_dir(path)
    return path


def get_credentials_path() -> str:
    """Get path to credentials.json file."""
    return os.path.join(get_data_dir(), "credentials.json")


def get_security_log_path() -> str:
    """Get path to security.log file."""
    return os.path.join(get_logs_dir(), "security.log")


CREDENTIALS_FILE = get_credentials_path()


# =============================================================================
# Audit Logging
# =============================================================================


def log_security_event(event_type: str, username: str, ip: str, details: str = "") -> None:
    """
    Log a security event to security.log.

    Event types: LOGIN_SUCCESS, LOGIN_FAILED, REAUTH_FAILED, ACCOUNT_LOCKED, PASSWORD_CHANGED,
                 ACCOUNT_CREATED, CSRF_FAILED, IP_BLOCKED, SETUP_REJECTED, SETUP_CODE_WRONG, LOGOUT,
                 ACCOUNT_UNLOCKED, SESSION_REVOKED, SESSIONS_REVOKED_ALL,
                 ADMIN_RESET_PASSWORD, ADMIN_DISABLE_2FA, ADMIN_SIGN_OUT_ALL,
                 ADMIN_UNLOCK (the admin command; address "local")

    Never pass a secret (password, session id, code) in any field.
    """
    timestamp = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    fields = [timestamp, event_type, username, ip]
    if details:
        fields.append(details)
    log_line = " ".join(
        "".join(ch if ch.isprintable() else "?" for ch in field[:512]) for field in fields
    )

    security_logger.info(log_line)

    # Also write to dedicated security log file
    try:
        log_path = get_security_log_path()
        # As root (the admin command), a new log file gets the folder's owner.
        owner = _owner_for(log_path)
        with open(log_path, "a", encoding="utf-8") as f:
            try:
                _keep_owner(f.fileno(), owner)
            except OSError:
                pass  # the line is still worth writing
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                f.write(log_line + "\n")
                f.flush()
                size = os.fstat(f.fileno()).st_size
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

        # Only a file this large is read and trimmed: most events cost one append.
        if size > SECURITY_LOG_TRIM_BYTES:
            _rotate_log_if_needed(
                log_path, max_lines=SECURITY_LOG_MAX_LINES, max_bytes=SECURITY_LOG_KEEP_BYTES
            )
    except OSError:
        pass  # Don't fail on log write errors


def _rotate_log_if_needed(
    log_path: str, max_lines: int = SECURITY_LOG_MAX_LINES, max_bytes: int | None = None
) -> None:
    """
    Keep only the newest ``max_lines`` lines (and at most ``max_bytes``) of a log.

    Holds an exclusive lock across the read and the rewrite. Works on bytes,
    so a damaged line cannot stop the trimming.
    """
    try:
        with open(log_path, "r+b") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                lines = f.read().splitlines(keepends=True)
                keep = lines[-max_lines:] if max_lines > 0 else []
                if max_bytes is not None:
                    total, start = 0, len(keep)
                    while start > 0 and total + len(keep[start - 1]) <= max_bytes:
                        start -= 1
                        total += len(keep[start])
                    keep = keep[start:]
                if len(keep) < len(lines):
                    f.seek(0)
                    f.write(b"".join(keep))
                    f.truncate()
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


# =============================================================================
# Credentials Storage
# =============================================================================


def is_setup_complete() -> bool:
    """Check if first-time setup has been completed."""
    return os.path.exists(CREDENTIALS_FILE)


def _check_counter_entries(entries: Any) -> None:
    if not isinstance(entries, dict) or any(
        not isinstance(entry, dict) or type(entry.get("count", 0)) is not int
        for entry in entries.values()
    ):
        raise ValueError("Invalid account counters")


def _parse_credential_record(raw: bytes) -> dict[str, Any]:
    """Reject malformed records before they can authenticate or be overwritten."""
    record = json.loads(raw.decode("utf-8"))
    if not isinstance(record, dict):
        raise ValueError("Invalid account record")
    version = record.get("version", 1)
    if type(version) is not int or not 1 <= version <= CREDENTIALS_VERSION:
        raise ValueError("Unsupported account version")
    password_hash = record.get("password_hash")
    if (
        not isinstance(record.get("username"), str)
        or not isinstance(password_hash, str)
        or not password_hash.isascii()
    ):
        raise ValueError("Invalid account credentials")
    # Absent in files written before sessions could be ended on logout.
    for key in ("session_epoch", "session_salt"):
        if not isinstance(record.get(key, ""), str):
            raise ValueError("Invalid session fields")
    if version >= 4 and not (record.get("session_salt") and record.get("session_epoch")):
        # Without them no session can be bound to this account.
        raise ValueError("Invalid session fields")
    if type(record.get("failed_attempts", 0)) is not int:
        raise ValueError("Invalid account counters")
    suspended = record.get("global_lock_suspended_until")
    if suspended is not None and not isinstance(suspended, str):
        raise ValueError("Invalid account counters")
    _check_counter_entries(record.get("failed_by_ip", {}))
    _check_counter_entries(record.get("failed_by_device", {}))
    for key in ("sessions", "trusted_devices"):
        entries = record.get(key, {})
        if not isinstance(entries, dict) or any(
            not isinstance(entry, dict) for entry in entries.values()
        ):
            raise ValueError("Invalid account sessions")
    totp = record.get("totp", {})
    if not isinstance(totp, dict) or type(totp.get("enabled", False)) is not bool:
        raise ValueError("Invalid two-step sign-in settings")
    codes = totp.get("backup_codes", [])
    if (
        any(not isinstance(totp.get(key, ""), str) for key in ("secret", "pending_secret"))
        or type(totp.get("last_step", 0)) is not int
        or not isinstance(codes, list)
        or any(not isinstance(code, str) for code in codes)
        # Two-step sign-in that is on but has no secret fails closed: nobody
        # can sign in, instead of the second step silently disappearing.
        or (totp.get("enabled") and not totp.get("secret"))
    ):
        raise ValueError("Invalid two-step sign-in settings")
    return record


def _read_credentials_file() -> dict[str, Any]:
    with open(CREDENTIALS_FILE, "rb") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_SH)
        try:
            raw = f.read()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    return _parse_credential_record(raw)


def load_credentials() -> dict[str, Any]:
    """Load credentials from JSON file with migration support."""
    if not is_setup_complete():
        return cast(dict[str, Any], {})

    try:
        creds = _read_credentials_file()

        if creds.get("version", 1) < CREDENTIALS_VERSION:
            # Re-read under the writer lock. A newer password or lockout may
            # have been saved since this read.
            def migrate(current: dict[str, Any]) -> dict[str, Any]:
                nonlocal creds
                creds = current
                return creds

            if not _locked_update(migrate):
                # Fail closed: an unsaved migration would get a new random
                # session salt on every read, and nothing could rely on it.
                return {}

        return creds
    except (OSError, ValueError, RecursionError):
        return {}


def account_is_readable() -> bool:
    """
    True when the account file itself is fine.

    ``load_credentials`` also returns nothing for a readable file of an older
    version that could not be saved in the current form.
    """
    try:
        return bool(_read_credentials_file())
    except (OSError, ValueError, RecursionError):
        return False


def _new_session_fields() -> dict[str, Any]:
    """Fields every version-4 record has, as a new account or migration starts them."""
    return {
        # Never changed after this: sessions are bound to salt and epoch.
        "session_salt": secrets.token_hex(32),
        "session_epoch": secrets.token_hex(16),
        "sessions": {},
        "trusted_devices": {},
        "failed_by_device": {},
        "totp": {"enabled": False},
    }


def _migrate_credentials(creds: dict[str, Any]) -> dict[str, Any]:
    """Upgrade the in-memory schema while preserving existing lockouts."""
    version = creds.get("version", 1)
    if version < 2:
        creds["version"] = 2
        version = 2
        creds.setdefault("updated_at", creds.get("created_at"))
        creds.setdefault("failed_attempts", 0)
        creds.setdefault("locked_until", None)
        creds.setdefault("last_login", None)
        creds.setdefault("last_login_ip", None)
    if version < 3:
        creds["version"] = 3
        version = 3
        creds.setdefault("failed_by_ip", {})
    if version < 4:
        creds["version"] = 4
        for key, value in _new_session_fields().items():
            if not creds.get(key):
                creds[key] = value
    return creds


def _report_unsaved(what: str, error: Exception) -> None:
    """Log why the account file was not saved. The reason never quotes the file."""
    if isinstance(error, OSError):
        reason = error.strerror or type(error).__name__
    else:
        reason = "it cannot be read"
    now = time.monotonic()
    with _NOT_WRITABLE_LOCK:
        last = _unsaved_logged.get((what, reason))
        if last is not None and now - last < _UNSAVED_LOG_SECONDS:
            return
        _unsaved_logged[(what, reason)] = now
    security_logger.error("%s %s could not be saved: %s.", what, CREDENTIALS_FILE, reason)


@contextmanager
def _account_lock() -> Iterator[None]:
    """
    Hold the lock for every change to the account file.

    It is on a file beside it that is never replaced. Raises OSError when it
    cannot be taken.
    """
    owner = _owner_for(CREDENTIALS_FILE)
    with open(CREDENTIALS_FILE + ".lock", "a", encoding="utf-8") as lock:
        _keep_owner(lock.fileno(), owner)
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _publish_new(temp_path: str, target: str) -> None:
    """
    Give a complete file its name, never replacing a file that has it already.

    The caller holds the account lock. Some disks have no hard links (exFAT,
    many USB sticks). There the name is looked up and the file renamed: the
    lock keeps every other BIND process out between the two, and a rename shows
    the complete file or nothing, also after a crash. Creating the name first
    and filling it afterwards could leave an empty account file behind, which
    would count as a finished setup.

    Raises FileExistsError when the name is taken, else OSError when it failed.
    """
    try:
        os.link(temp_path, target)
    except FileExistsError:
        raise
    except OSError:
        if os.path.lexists(target):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target) from None
        os.replace(temp_path, target)


def _save_credentials_raw(creds: dict[str, Any], *, create_only: bool = False) -> bool:
    """
    Publish a complete mode-0600 file, optionally only if no account exists.

    The caller holds the account lock.
    """
    temp_path = None
    try:
        owner = _owner_for(CREDENTIALS_FILE)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=os.path.dirname(CREDENTIALS_FILE) or ".",
            delete=False,
        ) as f:
            temp_path = f.name
            _keep_owner(f.fileno(), owner)
            json.dump(creds, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        if create_only:
            _publish_new(temp_path, CREDENTIALS_FILE)
        else:
            os.replace(temp_path, CREDENTIALS_FILE)
        return True
    except FileExistsError:
        return False  # not a failure: the account that exists stays
    except OSError as error:
        _report_unsaved("The account file", error)
        return False
    finally:
        _remove_temporary(temp_path)


def _remove_temporary(temp_path: str | None) -> None:
    """Remove a temporary file, unless it was renamed into place."""
    if temp_path is not None:
        with suppress(FileNotFoundError):
            os.unlink(temp_path)


def _write_pre_v4_copy(raw: bytes) -> None:
    """
    Keep the bytes of a version-3-or-older file before it becomes version 4.

    Older BIND versions refuse a version-4 file; this copy is the way back
    (see docs/MIGRATION.md). An existing copy is never overwritten. The caller
    holds the account lock. Raises OSError when the copy cannot be written, so
    the migration is not saved.
    """
    target = CREDENTIALS_FILE + PRE_V4_SUFFIX
    if os.path.exists(target):
        return
    owner = _owner_for(CREDENTIALS_FILE)
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=os.path.dirname(CREDENTIALS_FILE) or ".", delete=False
    ) as f:
        temp_path = f.name
        try:
            _keep_owner(f.fileno(), owner)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        except OSError:
            os.unlink(temp_path)
            raise
    try:
        _publish_new(temp_path, target)
    except FileExistsError:
        pass
    finally:
        _remove_temporary(temp_path)


def _locked_update(mutator: Callable[[dict[str, Any]], dict[str, Any] | None]) -> bool:
    """
    Serialize mutations on a stable lock inode while replacing the JSON atomically.

    The mutator must not hash passwords or call anything that takes this
    lock again (``load_credentials`` may): it runs while the lock is held.
    A mutator that has nothing to change returns None without touching the
    record, and the file is left as it is. Ended sessions and devices are
    dropped whenever the file is written. A change that is not saved is logged.
    """
    if not is_setup_complete():
        return False
    what = "A change to the account file"
    try:
        with _account_lock():
            with open(CREDENTIALS_FILE, "rb") as f:
                raw = f.read()
            record = _parse_credential_record(raw)
            migrating = record.get("version", 1) < CREDENTIALS_VERSION
            if migrating:
                what = "The upgrade of the older version of the account file"
            if record.get("version", 1) < 4:
                _write_pre_v4_copy(raw)
            creds = _migrate_credentials(record)
            updated = mutator(creds)
            if updated is None:
                if not migrating:
                    return True
                updated = creds  # unchanged by the mutator; the migration is saved
            _prune_records(updated)
            return _save_credentials_raw(updated)
    except (OSError, ValueError, RecursionError) as error:
        _report_unsaved(what, error)
        return False


class AccountNotSaved(Exception):
    """The account file could not be written (full disk, read-only folder)."""


def _report_not_writable() -> None:
    """Log, once per process, that sign-in data cannot be saved."""
    global _not_writable_logged
    with _NOT_WRITABLE_LOCK:
        if _not_writable_logged:
            return
        _not_writable_logged = True
    security_logger.error(
        "The account file %s cannot be saved: the data folder is not writable or the "
        "disk is full. Failed sign-ins cannot be counted, so every sign-in is refused "
        "as busy until the folder can be written again.",
        CREDENTIALS_FILE,
    )


def _account_file_writable() -> bool:
    """Write the record back unchanged: True when the account file can be saved."""
    if _locked_update(lambda creds: creds):
        return True
    _report_not_writable()
    return False


def _now() -> datetime:
    """The current UTC time: the one clock for lockouts and sessions (tests replace it)."""
    return datetime.now(timezone.utc)


def _parse_time(stamp: Any) -> datetime | None:
    """A stored ISO time as an aware datetime, or None when absent or unreadable."""
    if not stamp or not isinstance(stamp, str):
        return None
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _now_iso() -> str:
    """Return the current UTC time as a 'Z'-suffixed ISO-8601 string."""
    return _now().isoformat(timespec="microseconds").replace("+00:00", "Z")


# How far ahead of the clock a stored time may be. A session or remembered
# browser stamped further ahead was written while the clock was wrong (or by
# hand) and is treated as ended, so it cannot outlive its limits.
CLOCK_TOLERANCE = timedelta(minutes=2)


def _is_locked_until(locked_until: Any) -> bool:
    """
    True if the given ISO timestamp is a still-active lockout (future).

    A lockout never lasts longer than LOCKOUT_DURATION_MINUTES: one that ends
    later was set while the clock was wrong and does not count.
    """
    if not locked_until:
        return False
    try:
        locked_time = datetime.fromisoformat(str(locked_until).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return False
    if locked_time.tzinfo is None:
        locked_time = locked_time.replace(tzinfo=timezone.utc)
    now = _now()
    return now < locked_time <= now + timedelta(minutes=LOCKOUT_DURATION_MINUTES)


def _global_lock_suspended(creds: dict[str, Any]) -> bool:
    """
    True while the account-wide ceiling is suspended after the admin command.

    A time more than GLOBAL_LOCK_SUSPEND_MINUTES ahead was written while the
    clock was wrong (or by hand) and counts as not set.
    """
    until = _parse_time(creds.get("global_lock_suspended_until"))
    if until is None:
        return False
    now = _now()
    return now < until <= now + timedelta(minutes=GLOBAL_LOCK_SUSPEND_MINUTES)


def _suspend_global_lock_in(creds: dict[str, Any]) -> None:
    until = _now() + timedelta(minutes=GLOBAL_LOCK_SUSPEND_MINUTES)
    creds["global_lock_suspended_until"] = until.isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )


def _failure_is_stale(entry: dict[str, Any]) -> bool:
    """
    True when a record's last failure is older than the lockout window.

    Used for per-IP entries and for the account record's global counter. An entry with no (or an unreadable) ``last_failed_at`` was written by an
    older version, so its age is unknown: treat it as stale rather than let it
    count forever. A failure stamped in the future (beyond CLOCK_TOLERANCE)
    was counted while the clock was wrong and is stale too.
    """
    stamp = entry.get("last_failed_at")
    if not stamp:
        return True
    try:
        failed_at = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return True
    if failed_at.tzinfo is None:
        failed_at = failed_at.replace(tzinfo=timezone.utc)
    now = _now()
    if failed_at > now + CLOCK_TOLERANCE:
        return True
    return now - failed_at > timedelta(minutes=LOCKOUT_DURATION_MINUTES)


def _prune_ip_entries(failed_by_ip: dict[str, Any]) -> dict[str, Any]:
    """
    Drop per-IP entries that no longer count toward a lockout: entries with a
    zero count, entries whose lockout has expired (an expired lockout resets
    that IP to a fresh set of attempts), and unlocked entries whose last failure
    is older than the lockout window (occasional typos must not add up over
    months). Kept entries are those still counting toward a lockout or
    currently locked.
    """
    pruned: dict[str, Any] = {}
    for ip, entry in failed_by_ip.items():
        if not isinstance(entry, dict):
            continue
        locked_until = entry.get("locked_until")
        if locked_until and not _is_locked_until(locked_until):
            continue
        if _is_locked_until(locked_until):
            pruned[ip] = entry
            continue
        if int(entry.get("count", 0) or 0) > 0 and not _failure_is_stale(entry):
            pruned[ip] = entry
    return pruned


_common_passwords: frozenset[str] | None = None
_COMMON_PASSWORDS_LOCK = Lock()


def _load_common_passwords() -> frozenset[str]:
    """The shipped list of common passwords, read once (lower case)."""
    global _common_passwords
    with _COMMON_PASSWORDS_LOCK:
        if _common_passwords is None:
            try:
                with open(COMMON_PASSWORDS_FILE, encoding="utf-8") as f:
                    words = (line.strip() for line in f)
                    _common_passwords = frozenset(w for w in words if w and not w.startswith("#"))
            except OSError:
                # A broken install: the length rule still applies.
                security_logger.error(
                    "The list of common passwords could not be read: %s", COMMON_PASSWORDS_FILE
                )
                _common_passwords = frozenset()
        return _common_passwords


def validate_password(password: str, username: str | None = None) -> tuple[bool, str]:
    """
    Check a new password against the password rules.

    12 to 256 characters; not on the list of common passwords; does not
    contain the user name. Letter case does not matter for either check.
    Existing passwords are never checked against these rules.

    Returns:
        Tuple of (is_valid: bool, error_message: str)
    """
    if len(password) < PASSWORD_MIN_LENGTH:
        return False, f"Use at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return False, f"Use at most {PASSWORD_MAX_LENGTH} characters."
    folded = password.lower()
    if folded in _load_common_passwords():
        return False, "This password is on a list of commonly used passwords. Choose another."
    if username and username.lower() in folded:
        return False, "The password must not contain the user name. Choose another."
    return True, ""


def check_new_account(username: str, password: str) -> tuple[bool, str]:
    """Whether a first account may have this name and password: (ok, error message)."""
    if not re.match(r"^[a-zA-Z0-9_]{3,32}$", username):
        return False, "Username must be 3-32 characters, alphanumeric or underscore."
    return validate_password(password, username)


def save_credentials(username: str, password: str, ip: str = "") -> tuple[bool, str]:
    """
    Save new credentials to JSON file (first-time setup).

    Args:
        username: Admin username
        password: Plain text password (will be hashed)
        ip: Client IP for audit log (caller's responsibility to resolve)

    Returns:
        Tuple of (success: bool, message: str)
    """
    is_valid, error = check_new_account(username, password)
    if not is_valid:
        return False, error

    now = _now().isoformat(timespec="microseconds").replace("+00:00", "Z")
    try:
        password_hash = hash_password(password)
    except HashingBusy:
        return False, BUSY_MESSAGE

    credentials = {
        "version": CREDENTIALS_VERSION,
        "username": username,
        "password_hash": password_hash,
        "created_at": now,
        "updated_at": now,
        "failed_attempts": 0,
        "locked_until": None,
        "failed_by_ip": {},
        "last_login": None,
        "last_login_ip": None,
        **_new_session_fields(),
    }

    try:
        with _account_lock():
            saved = _save_credentials_raw(credentials, create_only=True)
    except OSError as error:
        _report_unsaved("The new account file", error)
        saved = False
    if saved:
        log_security_event("ACCOUNT_CREATED", username, ip)
        return True, "Account created successfully."
    return False, "Failed to save the account. The container log says why."


# =============================================================================
# Password hashing
# =============================================================================

# Argon2id with 46 MiB of memory, one pass, one lane (the OWASP minimum).
ARGON2_TIME_COST = 1
ARGON2_MEMORY_COST = 47104  # KiB
ARGON2_PARALLELISM = 1
_PRODUCTION_HASHER = PasswordHasher(
    time_cost=ARGON2_TIME_COST,
    memory_cost=ARGON2_MEMORY_COST,
    parallelism=ARGON2_PARALLELISM,
    type=Argon2Type.ID,
)
_PASSWORD_HASHER = _PRODUCTION_HASHER
# At most this many hash computations at once in one process, so a burst of
# sign-in requests cannot use up the memory of a small NAS. A request that
# cannot start one within HASH_WAIT_SECONDS gets a "busy" answer.
HASH_CONCURRENCY = 2
HASH_WAIT_SECONDS = 5.0
_HASH_SLOTS = BoundedSemaphore(HASH_CONCURRENCY)


class HashingBusy(Exception):
    """No hashing slot became free in time; nothing was checked or counted."""


@contextmanager
def _hash_slot() -> Iterator[None]:
    if not _HASH_SLOTS.acquire(timeout=HASH_WAIT_SECONDS):
        raise HashingBusy
    try:
        yield
    finally:
        _HASH_SLOTS.release()


def hash_password(password: str) -> str:
    """Hash a new password (Argon2id). Raises HashingBusy when no slot is free."""
    with _hash_slot():
        return _PASSWORD_HASHER.hash(password)


def _needs_rehash(stored_hash: str) -> bool:
    """True for any hash that is not Argon2id with the current parameters."""
    if not stored_hash.startswith("$argon2id$"):
        return True
    try:
        return _PASSWORD_HASHER.check_needs_rehash(stored_hash)
    except (InvalidHashError, ValueError):
        return True


def _hash_matches(stored_hash: Any, password: str) -> bool:
    """
    Check a password against a stored hash: Argon2 or an older werkzeug hash.

    The caller holds a hashing slot.
    """
    if not isinstance(stored_hash, str) or not stored_hash:
        return False
    if stored_hash.startswith("$argon2"):
        try:
            return _PASSWORD_HASHER.verify(stored_hash, password)
        except (VerificationError, InvalidHashError, ValueError):
            return False
    try:
        return check_password_hash(stored_hash, password)
    except (ValueError, OverflowError):
        # An unreadable stored hash cannot authenticate a request.
        return False


_dummy_hashes: dict[str, str] = {}
_DUMMY_HASH_LOCK = Lock()


def _dummy_hash(like: str | None = None) -> str:
    """
    A hash of a random secret, made the same way as ``like`` (else Argon2id).

    Checking a password against it takes as long as checking against the real
    hash and never succeeds. It is used when the account name is wrong or no
    account exists, so the response time does not tell which part was wrong.
    An account whose hash is still an older werkzeug one gets a dummy of the
    same kind until that hash is replaced at the next sign-in.
    """
    method = ""
    if like and not like.startswith("$argon2") and "$" in like:
        method = like.split("$", 1)[0]
    with _DUMMY_HASH_LOCK:
        cached = _dummy_hashes.get(method)
        if cached is not None:
            return cached
        secret = secrets.token_urlsafe(32)
        value = ""
        if method:
            try:
                value = generate_password_hash(secret, method=method)
            except (ValueError, TypeError, OverflowError):
                value = ""
        if not value:
            method = ""
            value = _dummy_hashes.get("") or _PASSWORD_HASHER.hash(secret)
        if len(_dummy_hashes) >= 4:
            _dummy_hashes.clear()
        _dummy_hashes[method] = value
        return value


@dataclass(frozen=True)
class AuthResult:
    """Outcome of one password check (see ``check_password``)."""

    ok: bool
    locked: bool = False
    minutes: int | None = None  # when locked
    busy: bool = False  # too many checks at once; nothing was counted
    username: str = ""
    # Session binding of the record the password was checked against, so a
    # session started from this check ends if the record changes meanwhile.
    binding: str = ""
    # Re-checks (``reauthenticate``) and second-factor codes:
    missing: bool = False  # password or code not given; nothing was checked
    totp_required: bool = False  # two-step sign-in is on, so a code is needed
    code_wrong: bool = False  # the password was right, the code was not
    unavailable: bool = False  # no code can be checked (two-step off, set-up expired)
    backup_codes: tuple[str, ...] = ()  # new codes, shown once (enabling)
    # Enabling: other sessions ended and other trusted devices forgotten.
    ended: tuple[int, int] = (0, 0)


def lockout_message(minutes: int | None) -> str:
    """The one message every refused-because-locked answer uses."""
    return f"Too many failed sign-in attempts. Try again in {minutes or 1} minutes."


def check_password(
    username: str | None,
    password: str,
    ip: str,
    *,
    device_id: str | None = None,
    purpose: str = "login",
) -> AuthResult:
    """
    The only place a password is checked.

    ``username=None`` checks the password of the account itself (a signed-in
    user confirming who they are). A locked client gets ``locked=True`` with
    no hashing work done. A wrong name or wrong password counts toward the
    lockout; on a wrong name the password is still checked, against a dummy
    hash, so timing does not reveal whether the name was right.

    On success nothing is recorded: the caller decides. Sign-in calls
    ``start_session`` once every step is done; a re-check by a signed-in
    user calls ``clear_failures``.

    ``device_id`` is the id of a trusted-device cookie the caller has
    verified (``trusted_device_id``). It only changes which lockout bucket
    applies: that device's own, instead of the address's and the
    account-wide one. An id the record does not know is ignored.

    On success, ``totp_required`` says whether two-step sign-in is on in the
    very record the password was checked against; a sign-in must decide on
    the second step from it, never from another read of the file.
    """
    try:
        with _hash_slot():
            # Everything from the lockout check to counting a failure happens
            # while holding a hashing slot, so parallel guesses from one
            # address cannot all pass the lockout check before any is counted.
            return _check_password_in_slot(username, password, ip, purpose, device_id)
    except HashingBusy:
        return AuthResult(ok=False, busy=True)


def _check_password_in_slot(
    username: str | None,
    password: str,
    ip: str,
    purpose: str,
    device_id: str | None,
) -> AuthResult:
    # Clears an expired account-wide lockout (and its counter) first.
    is_account_locked()
    # One read: the lockout, the name, the hash, the binding and whether a
    # second step is needed all come from this same record.
    creds = load_credentials()
    device = device_id if _is_trusted_device(creds, device_id) else None
    if creds:
        minutes = _lock_state(creds, ip or None, device)
        if minutes is not None:
            return AuthResult(ok=False, locked=True, minutes=minutes)

    stored_name = creds.get("username", "") if creds else ""
    stored_hash = str(creds.get("password_hash", "")) if creds else ""
    if username is None:
        name_ok = bool(creds)
    else:
        name_ok = bool(creds) and hmac.compare_digest(
            username.encode("utf-8", "surrogatepass"),
            str(stored_name).encode("utf-8", "surrogatepass"),
        )
    too_long = len(password) > PASSWORD_CHECK_MAX_LENGTH
    target = stored_hash if name_ok and not too_long else _dummy_hash(stored_hash)
    matched = _hash_matches(target, "" if too_long else password)

    if name_ok and not too_long and matched:
        if _needs_rehash(stored_hash):
            _rehash(stored_hash, password)
        if purpose == "login" and totp_enabled(creds) and not _account_file_writable():
            # The answer to a right password must not differ from the one to
            # a wrong password while failures cannot be counted.
            return AuthResult(ok=False, busy=True)
        return AuthResult(
            ok=True,
            username=str(stored_name),
            binding=session_version(creds) or "",
            totp_required=totp_enabled(creds),
        )

    if not creds:
        # No (readable) account: nothing to count, and nothing can sign in.
        # One that could not be upgraded is not a wrong password either.
        return AuthResult(ok=False, busy=account_is_readable())
    if purpose == "login":
        saved = record_failed_login(ip, device_id=device)
    else:
        saved = record_failed_login(
            ip, device_id=device, event="REAUTH_FAILED", details=f"purpose={purpose}"
        )
    if not saved:
        # An uncounted failure would allow unlimited guessing: refuse as busy.
        _report_not_writable()
        return AuthResult(ok=False, busy=True)
    locked, minutes = is_account_locked(ip=ip or None, device_id=device)
    return AuthResult(ok=False, locked=locked, minutes=minutes if locked else None)


def _rehash(verified_hash: str, password: str) -> None:
    """
    Replace an older or weaker hash after the password proved right.

    The caller holds a hashing slot. The hash is replaced only if the stored
    one is still the one that was verified. Sessions are bound to the session
    salt and epoch, not the hash, so this signs nobody out.
    """
    new_hash = _PASSWORD_HASHER.hash(password)

    def update(current: dict[str, Any]) -> dict[str, Any]:
        if current.get("password_hash") == verified_hash:
            current["password_hash"] = new_hash
        return current

    _locked_update(update)


def change_password(
    current_password: str,
    new_password: str,
    ip: str = "",
    *,
    device_id: str | None = None,
    totp_code: str | None = None,
) -> tuple[bool, str, int]:
    """
    Change the admin password.

    Args:
        current_password: Current plain text password for verification
        new_password: New plain text password
        ip: Client IP for audit log (caller's responsibility to resolve)
        device_id: The browser's verified trusted device (its lockout bucket)
        totp_code: The authenticator or backup code, needed when two-step
            sign-in is on

    Returns:
        Tuple of (success, message, HTTP status). A wrong current password
        counts toward the lockout like a wrong sign-in; a locked client gets
        status 429 with the lockout message.
    """
    account = load_credentials()
    if not account:
        return False, "No credentials found.", 400

    # The new password is checked first: it costs no hashing and reveals
    # nothing, and a typo in it should not use up a sign-in attempt.
    is_valid, error = validate_password(new_password, str(account.get("username", "")))
    if not is_valid:
        return False, error, 400

    result = reauthenticate(current_password, totp_code, ip, "password_change", device_id=device_id)
    if result.busy:
        return False, BUSY_MESSAGE, 503
    if result.locked:
        return False, lockout_message(result.minutes), 429
    if result.missing:
        if current_password:
            return False, CODE_NEEDED_MESSAGE, 403
        return False, "Enter your current password.", 400
    if result.code_wrong:
        return False, WRONG_CODE_MESSAGE, 400
    if not result.ok:
        return False, "Current password is incorrect.", 400

    verified_binding = result.binding
    try:
        new_hash = hash_password(new_password)
    except HashingBusy:
        return False, BUSY_MESSAGE, 503
    changed = False

    def update(current: dict[str, Any]) -> dict[str, Any]:
        nonlocal changed
        # Only if the record is still the one the current password was
        # checked against. A password change (or sign-out) meanwhile rotated
        # the epoch; it must not be overridden on the strength of the old
        # password. A rehash keeps the epoch, so it does not get in the way.
        if session_version(current) == verified_binding:
            current["password_hash"] = new_hash
            current["updated_at"] = _now_iso()
            # A new epoch ends every session, this one included.
            _end_all_sessions_in(current)
            changed = True
        return current

    if not _locked_update(update):
        return False, "Failed to save new password.", 500
    if not changed:
        return False, "Current password is incorrect.", 400
    log_security_event("PASSWORD_CHANGED", result.username, ip)
    return True, "Password changed successfully.", 200


def _minutes_remaining(locked_until: Any) -> int:
    """Whole minutes (rounded up, min 1) until the given ISO lockout expires."""
    locked_time = datetime.fromisoformat(str(locked_until).replace("Z", "+00:00"))
    remaining = (locked_time - _now()).total_seconds() / 60
    return int(remaining) + 1


def _bucket_lock_minutes(entry: Any) -> int | None:
    """Minutes left on a counter entry's lockout, or None when it is not locked."""
    if isinstance(entry, dict) and _is_locked_until(entry.get("locked_until")):
        return _minutes_remaining(entry["locked_until"])
    return None


def _lock_state(creds: dict[str, Any], ip: str | None, device_id: str | None) -> int | None:
    """
    Minutes left when this client is locked out, from a loaded record, else None.

    A trusted device has its own bucket and is neither blocked by the per-IP
    lockout nor by the account-wide ceiling. Everyone else is checked against
    the ceiling and their address's bucket.
    """
    if device_id:
        return _bucket_lock_minutes(creds.get("failed_by_device", {}).get(device_id))
    if not _global_lock_suspended(creds) and _is_locked_until(creds.get("locked_until")):
        return _minutes_remaining(creds["locked_until"])
    if ip:
        return _bucket_lock_minutes(creds.get("failed_by_ip", {}).get(ip))
    return None


def is_account_locked(
    ip: str | None = None, device_id: str | None = None
) -> tuple[bool, int | None]:
    """
    Check whether authentication is currently locked.

    Two layers are evaluated:
      1. Global ceiling (``locked_until`` / ``failed_attempts``): trips only at
         GLOBAL_MAX_FAILED_ATTEMPTS total failures across all source IPs, so a
         distributed attack is still stopped while a single misbehaving IP can
         no longer DoS the only account.
      2. Per-IP lockout (``failed_by_ip[ip]``): today's semantics (5 failures →
         15 min) scoped to the requesting source IP.

    With ``device_id`` (a browser holding a valid trusted-device cookie) only
    that device's own bucket ``failed_by_device[device_id]`` counts instead.

    When ``ip`` is None only the global ceiling is checked (used by callers that
    have no request context).

    Expired lockouts are cleared in place under an exclusive lock; clearing the
    global lockout emits ACCOUNT_UNLOCKED exactly as before.

    Returns:
        Tuple of (is_locked: bool, minutes_remaining: Optional[int])
    """
    creds = load_credentials()
    if not creds:
        return False, None

    # --- Global ceiling -----------------------------------------------------
    global_locked_until = creds.get("locked_until")
    if global_locked_until and not _is_locked_until(global_locked_until):
        # Global lockout expired — clear it (and reset the global counter) under
        # the lock, preserving the ACCOUNT_UNLOCKED audit event.
        cleared: dict[str, bool] = {}

        def _clear_global(c: dict[str, Any]) -> dict[str, Any]:
            # Re-check under the lock: another worker may have set a fresh
            # lockout since the unlocked read above.
            if _is_locked_until(c.get("locked_until")):
                return c
            if c.get("locked_until"):
                cleared["global"] = True
            c["locked_until"] = None
            c["failed_attempts"] = 0
            c["last_failed_at"] = None
            return c

        if _locked_update(_clear_global) and cleared.get("global"):
            try:
                client_ip = get_client_ip(request)
            except RuntimeError:
                client_ip = "0.0.0.0"
            log_security_event(
                "ACCOUNT_UNLOCKED",
                creds.get("username", "unknown"),
                client_ip,
            )

    minutes = _lock_state(creds, ip, device_id)
    return (True, minutes) if minutes is not None else (False, None)


def _bump_counter(entry: Any) -> tuple[dict[str, Any], bool]:
    """One more failure on a per-IP or per-device entry; True when it locks now."""
    if not isinstance(entry, dict):
        entry = {"count": 0, "locked_until": None}
    if entry.get("locked_until") and not _is_locked_until(entry.get("locked_until")):
        # The previous lockout has expired: start a fresh set of attempts.
        entry = {"count": 0, "locked_until": None}
    elif not entry.get("locked_until") and _failure_is_stale(entry):
        # Old failures outside the lockout window no longer count.
        entry = {"count": 0, "locked_until": None}
    entry["count"] = int(entry.get("count", 0)) + 1
    entry["last_failed_at"] = _now_iso()
    locked_now = False
    if entry["count"] >= MAX_FAILED_ATTEMPTS and not _is_locked_until(entry.get("locked_until")):
        lock_time = _now() + timedelta(minutes=LOCKOUT_DURATION_MINUTES)
        entry["locked_until"] = lock_time.isoformat(timespec="microseconds").replace("+00:00", "Z")
        locked_now = True
    return entry, locked_now


def _count_failure_in(
    creds: dict[str, Any], ip: str, device_id: str | None, events: dict[str, Any]
) -> None:
    """
    Count one failed attempt in a record held under the lock.

    A trusted device counts only in its own bucket. Anyone else counts in
    their address's bucket and toward the account-wide ceiling.
    """
    events["username"] = creds.get("username", "unknown")
    if device_id:
        buckets = creds.get("failed_by_device", {})
        if not isinstance(buckets, dict):
            buckets = {}
        entry, locked_now = _bump_counter(buckets.get(device_id))
        buckets[device_id] = entry
        creds["failed_by_device"] = _prune_ip_entries(buckets)
        events["attempts"] = entry["count"]
        if locked_now:
            events["locked_scopes"] = ["device"]
        return

    # Global counter. Failures older than the lockout window no longer
    # count, so a slow trickle (a few per month) cannot reach the ceiling.
    # A file from an older version has no stamp, so its count restarts.
    if _failure_is_stale(creds) and not _is_locked_until(creds.get("locked_until")):
        creds["failed_attempts"] = 0
    creds["failed_attempts"] = int(creds.get("failed_attempts", 0)) + 1
    creds["last_failed_at"] = _now_iso()

    failed_by_ip = creds.get("failed_by_ip", {})
    if not isinstance(failed_by_ip, dict):
        failed_by_ip = {}
    entry, ip_locked = _bump_counter(failed_by_ip.get(ip))
    failed_by_ip[ip] = entry
    # Prune stale entries (expired + zero count); the active entry survives.
    creds["failed_by_ip"] = _prune_ip_entries(failed_by_ip)
    events["attempts"] = entry["count"]
    scopes = ["ip"] if ip_locked else []

    # Global ceiling lockout (not while the admin command suspended it)
    if creds["failed_attempts"] >= GLOBAL_MAX_FAILED_ATTEMPTS and not _global_lock_suspended(creds):
        lock_time = _now() + timedelta(minutes=LOCKOUT_DURATION_MINUTES)
        creds["locked_until"] = lock_time.isoformat(timespec="microseconds").replace("+00:00", "Z")
        scopes.append("global")
    if scopes:
        events["locked_scopes"] = scopes


def _log_failure(
    events: dict[str, Any], event: str, ip: str, details: str, device_id: str | None
) -> None:
    username = events.get("username", "unknown")
    parts = [details] if details else []
    if device_id:
        parts.append(f"device={device_id}")
    parts.append(f"attempt={events.get('attempts')}")
    log_security_event(event, username, ip, " ".join(parts))
    for scope in events.get("locked_scopes", []):
        log_security_event(
            "ACCOUNT_LOCKED",
            username,
            ip,
            f"scope={scope} duration={LOCKOUT_DURATION_MINUTES}min",
        )


def record_failed_login(
    ip: str,
    *,
    device_id: str | None = None,
    event: str = "LOGIN_FAILED",
    details: str = "",
) -> bool:
    """
    Record a failed login attempt. Returns False when it could not be saved.

    Increments both the per-IP counter (locking that IP at MAX_FAILED_ATTEMPTS)
    and the global counter (locking the whole account at the
    GLOBAL_MAX_FAILED_ATTEMPTS ceiling); for a trusted device only that
    device's counter. The full read-modify-write runs under a single
    exclusive lock so concurrent workers cannot lose an increment.

    Audit events (LOGIN_FAILED, ACCOUNT_LOCKED) are emitted after the locked
    write using the values captured during mutation.
    """
    events: dict[str, Any] = {}

    def _mutate(creds: dict[str, Any]) -> dict[str, Any]:
        _count_failure_in(creds, ip, device_id, events)
        return creds

    if not _locked_update(_mutate):
        return False
    _log_failure(events, event, ip, details, device_id)
    return True


def _clear_failures_in(creds: dict[str, Any], ip: str, device_id: str | None = None) -> None:
    if device_id:
        # A trusted device never counted in the shared buckets, so its success
        # does not clear them either.
        buckets = creds.get("failed_by_device", {})
        if isinstance(buckets, dict):
            buckets.pop(device_id, None)
            creds["failed_by_device"] = _prune_ip_entries(buckets)
        else:
            creds["failed_by_device"] = {}
        return
    creds["failed_attempts"] = 0
    creds["last_failed_at"] = None
    creds["locked_until"] = None
    failed_by_ip = creds.get("failed_by_ip", {})
    if isinstance(failed_by_ip, dict):
        failed_by_ip.pop(ip, None)
        creds["failed_by_ip"] = _prune_ip_entries(failed_by_ip)
    else:
        creds["failed_by_ip"] = {}


def clear_failures(ip: str, device_id: str | None = None) -> bool:
    """
    Forget failed attempts after the right password, without counting a sign-in.

    Clears the global counter and lockout and this IP's entry. Other IPs'
    counters are left alone (a right password from one source does not prove
    that attempts from another source are benign). For a trusted device only
    that device's counter is cleared. Used when a signed-in user confirms
    their password; ``last_login`` is not touched. Returns False when the
    change could not be saved.
    """

    def _mutate(creds: dict[str, Any]) -> dict[str, Any]:
        _clear_failures_in(creds, ip, device_id)
        return creds

    return _locked_update(_mutate)


def record_successful_login(ip: str) -> None:
    """
    Record a successful login.

    Clears failures like ``clear_failures`` and stamps ``last_login``. The
    full read-modify-write runs under a single exclusive lock.
    """
    events: dict[str, Any] = {}

    def _mutate(creds: dict[str, Any]) -> dict[str, Any]:
        events["username"] = creds.get("username", "unknown")
        _clear_failures_in(creds, ip)
        creds["last_login"] = _now_iso()
        creds["last_login_ip"] = ip
        return creds

    if not _locked_update(_mutate):
        return

    log_security_event("LOGIN_SUCCESS", events.get("username", "unknown"), ip)


def session_version(creds: dict[str, Any]) -> str | None:
    """
    The value a signed cookie is bound to, without putting a secret in it.

    It covers the account's session salt (made once, never changed) and the
    session epoch. Rotating the epoch (sign-out, password change) ends every
    session. The password hash is not part of it, so replacing an older hash
    with an Argon2id one signs nobody out. None when the record has no salt or
    no epoch: nothing can be bound to it.
    """
    salt = creds.get("session_salt")
    epoch = creds.get("session_epoch")
    if not (isinstance(salt, str) and salt and isinstance(epoch, str) and epoch):
        return None
    return hashlib.sha256(f"{salt}\n{epoch}".encode()).hexdigest()


def rotate_session_epoch() -> bool:
    """
    Replace the session epoch so every signed cookie issued so far stops working.

    Runs under the same lock and atomic write as every other credentials
    change. Returns False if the record could not be updated.
    """

    def _rotate(creds: dict[str, Any]) -> dict[str, Any]:
        creds["session_epoch"] = secrets.token_hex(16)
        return creds

    return _locked_update(_rotate)


# =============================================================================
# Sessions
# =============================================================================

# A sign-in lasts at most SESSION_ABSOLUTE_DAYS and ends after
# SESSION_IDLE_MINUTES without a request the user caused. The last-seen time
# is written at most once per SESSION_TOUCH_SECONDS, so an active page does not
# cost a file write per request.
SESSION_IDLE_MINUTES = 30
SESSION_ABSOLUTE_DAYS = 7
SESSION_TOUCH_SECONDS = 60
MAX_SESSIONS = 50
_USER_AGENT_MAX = 200
_SID_MAX_LENGTH = 128


def session_public_id(sid: str) -> str:
    """The id a session is shown and revoked by. The session id itself is never shown."""
    return hashlib.sha256(sid.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _clean_user_agent(value: Any) -> str:
    text = value if isinstance(value, str) else ""
    return "".join(ch for ch in text if ch.isprintable())[:_USER_AGENT_MAX]


def _session_end_reason(entry: Any, now: datetime) -> str | None:
    """
    None for a live session record, else why it ended: "expired" or "idle".

    A session stamped in the future (beyond CLOCK_TOLERANCE) was started or
    used while the clock was wrong; it has ended ("expired").
    """
    if not isinstance(entry, dict):
        return "expired"
    created = _parse_time(entry.get("created_at"))
    last_seen = _parse_time(entry.get("last_seen_at"))
    if created is None or now - created >= timedelta(days=SESSION_ABSOLUTE_DAYS):
        return "expired"
    if created > now + CLOCK_TOLERANCE or (
        last_seen is not None and last_seen > now + CLOCK_TOLERANCE
    ):
        return "expired"
    if last_seen is None or now - last_seen >= timedelta(minutes=SESSION_IDLE_MINUTES):
        return "idle"
    return None


def _prune_sessions(creds: dict[str, Any]) -> None:
    sessions = creds.get("sessions")
    if not isinstance(sessions, dict):
        creds["sessions"] = {}
        return
    now = _now()
    live = {
        sid: entry for sid, entry in sessions.items() if _session_end_reason(entry, now) is None
    }
    if len(live) > MAX_SESSIONS:
        newest = sorted(live, key=lambda sid: str(live[sid].get("last_seen_at")), reverse=True)
        live = {sid: live[sid] for sid in newest[:MAX_SESSIONS]}
    creds["sessions"] = live


def _prune_records(creds: dict[str, Any]) -> None:
    """Drop what no longer counts before every write (see ``_locked_update``)."""
    _prune_sessions(creds)
    _prune_devices(creds)


@dataclass(frozen=True)
class SessionStart:
    """A started session and the trusted device it was started on."""

    sid: str
    device_id: str
    # The value for the trusted-device cookie: a new one, or None when the
    # browser's valid cookie was kept.
    device_cookie: str | None


def start_session(
    ip: str,
    user_agent: str,
    binding: str,
    *,
    device_id: str | None = None,
    record_login: bool = True,
    second_factor_done: bool = False,
) -> SessionStart | None:
    """
    Record a complete sign-in: a new session, and the browser as a trusted device.

    Only if the record is still the one the password was checked against
    (``binding``): a password change or "sign out everywhere" meanwhile
    voids the sign-in. With two-step sign-in on in the record, nothing is
    started unless the caller says the code was checked
    (``second_factor_done``), so a caller that got the second step wrong
    cannot sign anyone in with the password alone. ``device_id`` is the browser's verified trusted-device
    id; it is kept and its last use refreshed. Without one (or when it was
    forgotten meanwhile) a new device is made and its cookie value returned.
    With ``record_login`` the failed-attempt counters are cleared and
    ``last_login`` is stamped in the same write, and LOGIN_SUCCESS is logged.
    Returns None when nothing was started; raises AccountNotSaved when the
    account file could not be read or written.
    """
    sid = secrets.token_urlsafe(32)
    new_id = secrets.token_hex(8)
    new_secret = secrets.token_urlsafe(32)
    events: dict[str, Any] = {}
    clean_agent = _clean_user_agent(user_agent)

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        current = session_version(creds)
        if not binding or current is None or not hmac.compare_digest(current, binding):
            return None
        if totp_enabled(creds) and not second_factor_done:
            events["second_factor_missing"] = True
            return None
        stamp = _now_iso()
        devices = creds.get("trusted_devices")
        if not isinstance(devices, dict):
            devices = {}
        if device_id and isinstance(devices.get(device_id), dict):
            device = device_id
            devices[device]["last_used_at"] = stamp
        else:
            device = new_id
            devices[device] = {
                "secret_hash": _device_secret_hash(new_secret),
                "created_at": stamp,
                "last_used_at": stamp,
                "user_agent": clean_agent,
                "ip": ip,
            }
            events["new_device"] = device
        creds["trusted_devices"] = devices
        if record_login:
            _clear_failures_in(creds, ip, device_id if device == device_id else None)
            creds["last_login"] = stamp
            creds["last_login_ip"] = ip
        sessions = creds.get("sessions")
        if not isinstance(sessions, dict):
            sessions = {}
        sessions[sid] = {
            "created_at": stamp,
            "last_seen_at": stamp,
            "ip": ip,
            "last_ip": ip,
            "user_agent": clean_agent,
            "device": device,
        }
        creds["sessions"] = sessions
        events["username"] = creds.get("username", "unknown")
        events["device"] = device
        return creds

    saved = _locked_update(_mutate)
    if events.get("second_factor_missing"):
        security_logger.error("A sign-in without the second step was refused.")
    if not saved:
        _report_not_writable()
        raise AccountNotSaved
    if "username" not in events:
        return None
    username = events["username"]
    if record_login:
        log_security_event("LOGIN_SUCCESS", username, ip)
    cookie = None
    if events.get("new_device"):
        cookie = f"{new_id}.{new_secret}"
        log_security_event("DEVICE_TRUSTED", username, ip, f"device={new_id}")
    return SessionStart(sid=sid, device_id=events["device"], device_cookie=cookie)


def check_session(
    creds: dict[str, Any], sid: Any, binding: Any, *, ip: str, touch: bool
) -> tuple[bool, str | None]:
    """
    Whether a cookie's session is signed in, from an already loaded record.

    Returns (signed_in, reason); reason is "idle" or "expired" when the
    session existed but ended by time, else None. With ``touch`` (a request
    the user caused) the last-seen time is moved on, written at most once a
    minute; background requests never extend a session.
    """
    if not creds or not isinstance(sid, str) or not isinstance(binding, str):
        return False, None
    if not sid or len(sid) > _SID_MAX_LENGTH or not binding.isascii():
        return False, None
    current = session_version(creds)
    if current is None or not hmac.compare_digest(current, binding):
        return False, None
    sessions = creds.get("sessions")
    entry = sessions.get(sid) if isinstance(sessions, dict) else None
    if entry is None:
        return False, None
    now = _now()
    reason = _session_end_reason(entry, now)
    if reason is not None:
        return False, reason
    if touch:
        last_seen = _parse_time(entry.get("last_seen_at"))
        if last_seen is None or now - last_seen >= timedelta(seconds=SESSION_TOUCH_SECONDS):
            _touch_session(sid, ip)
    return True, None


def _touch_session(sid: str, ip: str) -> None:
    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        sessions = creds.get("sessions")
        entry = sessions.get(sid) if isinstance(sessions, dict) else None
        # Re-checked under the lock: an ended session is never revived.
        if entry is None or _session_end_reason(entry, _now()) is not None:
            return None
        entry["last_seen_at"] = _now_iso()
        entry["last_ip"] = ip
        return creds

    _locked_update(_mutate)


def end_session(sid: Any) -> bool:
    """Ensure this session is gone. A concurrent sign-out is also a success."""
    if not isinstance(sid, str) or not sid:
        return False

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        sessions = creds.get("sessions")
        if not isinstance(sessions, dict) or sid not in sessions:
            return None
        del sessions[sid]
        return creds

    return _locked_update(_mutate)


def list_sessions(creds: dict[str, Any], current_sid: Any) -> list[dict[str, Any]]:
    """The live sessions for the devices list, newest activity first. No secrets."""
    sessions = creds.get("sessions")
    if not isinstance(sessions, dict):
        return []
    now = _now()
    out = []
    for sid, entry in sessions.items():
        if _session_end_reason(entry, now) is not None:
            continue
        out.append(
            {
                "id": session_public_id(sid),
                "current": isinstance(current_sid, str) and hmac.compare_digest(sid, current_sid),
                "created_at": entry.get("created_at"),
                "last_seen_at": entry.get("last_seen_at"),
                "ip": entry.get("last_ip") or entry.get("ip"),
                "user_agent": _clean_user_agent(entry.get("user_agent")),
            }
        )
    out.sort(key=lambda item: str(item["last_seen_at"]), reverse=True)
    return out


def revoke_session(public_id: str) -> dict[str, Any] | None:
    """
    End the session shown as ``public_id``.

    Its trusted device, if any, is forgotten too, and every other session on
    that device ends. Returns the removed record (with its ``sid``) or None
    when there is none.
    """
    removed: dict[str, Any] = {}

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        sessions = creds.get("sessions")
        if not isinstance(sessions, dict):
            return None
        for sid in list(sessions):
            if hmac.compare_digest(session_public_id(sid), public_id):
                removed.update(sessions.pop(sid), sid=sid)
                # Signing out one device also forgets it as a trusted device,
                # with every other session it holds.
                _forget_device_in(creds, removed.get("device"), end_sessions=True)
                return creds
        return None

    if not _locked_update(_mutate) or not removed:
        return None
    return removed


def revoke_all_sessions() -> bool:
    """Sign out everywhere: new epoch, no sessions, no remembered devices."""

    def _mutate(creds: dict[str, Any]) -> dict[str, Any]:
        _end_all_sessions_in(creds)
        return creds

    return _locked_update(_mutate)


def _clear_all_failures_in(creds: dict[str, Any]) -> None:
    """Forget every failed attempt and lockout: account-wide, per address, per device."""
    creds["failed_attempts"] = 0
    creds["last_failed_at"] = None
    creds["locked_until"] = None
    creds["failed_by_ip"] = {}
    creds["failed_by_device"] = {}


def admin_unlock() -> bool:
    """
    Clear every lockout and failed-attempt counter (admin command). False if not saved.

    The account-wide ceiling is then suspended for GLOBAL_LOCK_SUSPEND_MINUTES,
    so the owner can sign in while someone keeps guessing from many addresses.
    """

    def _mutate(creds: dict[str, Any]) -> dict[str, Any]:
        _clear_all_failures_in(creds)
        _suspend_global_lock_in(creds)
        return creds

    return _locked_update(_mutate)


def admin_reset_password(new_password: str) -> tuple[bool, str]:
    """
    Set a new password without the old one (admin command, run on the host).

    The password rules apply. Every lockout is cleared (and the account-wide
    ceiling suspended for GLOBAL_LOCK_SUSPEND_MINUTES, as by ``admin_unlock``),
    every session ends and every remembered browser is forgotten. Two-step
    sign-in is left as it is. Returns (success, message); the message never holds the password.
    """
    account = load_credentials()
    if not account:
        return False, "The account file cannot be read."
    is_valid, error = validate_password(new_password, str(account.get("username", "")))
    if not is_valid:
        return False, error
    try:
        new_hash = hash_password(new_password)
    except HashingBusy:
        return False, BUSY_MESSAGE

    def _mutate(creds: dict[str, Any]) -> dict[str, Any]:
        creds["password_hash"] = new_hash
        creds["updated_at"] = _now_iso()
        _clear_all_failures_in(creds)
        _suspend_global_lock_in(creds)
        _end_all_sessions_in(creds)
        return creds

    if not _locked_update(_mutate):
        return False, "The account file could not be saved."
    return True, ""


def _end_all_sessions_in(creds: dict[str, Any]) -> None:
    creds["session_epoch"] = secrets.token_hex(16)
    creds["sessions"] = {}
    creds["trusted_devices"] = {}


def _end_other_sessions_in(creds: dict[str, Any], keep_sid: Any) -> tuple[int, int]:
    """
    End every session but ``keep_sid`` and forget every trusted device but its own.

    The epoch is rotated, so anything else bound to the old one (a copied
    cookie, a pending sign-in) ends too; the kept session must take the new
    binding (``session_version``). Without a live ``keep_sid`` everything
    ends. Returns how many sessions ended and how many devices were forgotten.
    """
    sessions = creds.get("sessions")
    sessions = sessions if isinstance(sessions, dict) else {}
    devices = creds.get("trusted_devices")
    devices = devices if isinstance(devices, dict) else {}
    kept = sessions.get(keep_sid) if isinstance(keep_sid, str) and keep_sid else None
    if not isinstance(kept, dict) or _session_end_reason(kept, _now()) is not None:
        kept = None
    kept_device = kept.get("device") if kept is not None else None
    creds["session_epoch"] = secrets.token_hex(16)
    creds["sessions"] = {keep_sid: kept} if kept is not None else {}
    creds["trusted_devices"] = (
        {kept_device: devices[kept_device]}
        if isinstance(kept_device, str) and isinstance(devices.get(kept_device), dict)
        else {}
    )
    return (
        len(sessions) - len(creds["sessions"]),
        len(devices) - len(creds["trusted_devices"]),
    )


# =============================================================================
# Trusted devices
# =============================================================================

# A browser that completed a sign-in gets a cookie that marks it as a
# trusted device. It never replaces the password or the second step: it only
# gives that browser its own lockout bucket, so someone else's wrong
# passwords (one address, or the whole account) cannot lock the owner out.
DEVICE_COOKIE = "bind_device"
DEVICE_DAYS = 90
MAX_TRUSTED_DEVICES = 20
_DEVICE_ID_RE = re.compile(r"[0-9a-f]{16}")
_DEVICE_SECRET_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")
_DUMMY_DEVICE_HASH = hashlib.sha256(b"no such device").hexdigest()


def _device_secret_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("ascii")).hexdigest()


def _device_is_stale(entry: Any, now: datetime) -> bool:
    if not isinstance(entry, dict):
        return True
    used = _parse_time(entry.get("last_used_at")) or _parse_time(entry.get("created_at"))
    if used is None or used > now + CLOCK_TOLERANCE:
        # Used "in the future": stamped while the clock was wrong.
        return True
    return now - used >= timedelta(days=DEVICE_DAYS)


def _is_trusted_device(creds: dict[str, Any], device_id: Any) -> bool:
    if not isinstance(device_id, str) or not device_id:
        return False
    devices = creds.get("trusted_devices")
    entry = devices.get(device_id) if isinstance(devices, dict) else None
    return entry is not None and not _device_is_stale(entry, _now())


def trusted_device_id(creds: dict[str, Any], cookie_value: Any) -> str | None:
    """
    The id of the trusted device a ``bind_device`` cookie proves, else None.

    The cookie is ``<id>.<secret>``. Only the secret's SHA-256 is stored and
    it is compared in constant time; a cookie with a wrong secret, an unknown
    or stale id, or a malformed value is treated as no cookie at all.
    """
    if not isinstance(cookie_value, str) or len(cookie_value) > 100:
        return None
    device_id, _, secret = cookie_value.partition(".")
    if not _DEVICE_ID_RE.fullmatch(device_id) or not _DEVICE_SECRET_RE.fullmatch(secret):
        return None
    devices = creds.get("trusted_devices")
    entry = devices.get(device_id) if isinstance(devices, dict) else None
    stored = entry.get("secret_hash") if isinstance(entry, dict) else None
    expected = stored if isinstance(stored, str) and stored.isascii() else _DUMMY_DEVICE_HASH
    matches = hmac.compare_digest(_device_secret_hash(secret), expected)
    if not matches or expected is _DUMMY_DEVICE_HASH or _device_is_stale(entry, _now()):
        return None
    return device_id


def _prune_devices(creds: dict[str, Any]) -> None:
    devices = creds.get("trusted_devices")
    if not isinstance(devices, dict):
        devices = {}
    now = _now()
    live = {dev: entry for dev, entry in devices.items() if not _device_is_stale(entry, now)}
    if len(live) > MAX_TRUSTED_DEVICES:
        newest = sorted(live, key=lambda dev: str(live[dev].get("last_used_at")), reverse=True)
        live = {dev: live[dev] for dev in newest[:MAX_TRUSTED_DEVICES]}
    creds["trusted_devices"] = live
    buckets = creds.get("failed_by_device")
    if not isinstance(buckets, dict):
        buckets = {}
    creds["failed_by_device"] = _prune_ip_entries(
        {dev: entry for dev, entry in buckets.items() if dev in live}
    )


def _forget_device_in(creds: dict[str, Any], device_id: Any, *, end_sessions: bool) -> bool:
    devices = creds.get("trusted_devices")
    if not isinstance(device_id, str) or not isinstance(devices, dict):
        return False
    found = devices.pop(device_id, None) is not None
    sessions = creds.get("sessions")
    if isinstance(sessions, dict):
        for sid in list(sessions):
            entry = sessions[sid]
            if isinstance(entry, dict) and entry.get("device") == device_id:
                if end_sessions:
                    del sessions[sid]
                else:
                    entry["device"] = None
    return found


def forget_device(device_id: str) -> bool:
    """
    Forget one trusted device ("remembered devices" list). True if it existed.

    Its sessions stay signed in; they simply no longer belong to a trusted
    device. The browser's cookie then counts as no cookie.
    """
    found: list[bool] = []

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        if not _forget_device_in(creds, device_id, end_sessions=False):
            return None
        found.append(True)
        return creds

    return _locked_update(_mutate) and bool(found)


def list_remembered_devices(creds: dict[str, Any]) -> list[dict[str, Any]]:
    """Trusted devices without a live session, most recently used first. No secrets."""
    devices = creds.get("trusted_devices")
    if not isinstance(devices, dict):
        return []
    now = _now()
    sessions = creds.get("sessions")
    in_use = {
        entry.get("device")
        for entry in (sessions.values() if isinstance(sessions, dict) else [])
        if _session_end_reason(entry, now) is None
    }
    out = [
        {
            "id": dev,
            "created_at": entry.get("created_at"),
            "last_used_at": entry.get("last_used_at"),
            "user_agent": _clean_user_agent(entry.get("user_agent")),
            "ip": entry.get("ip"),
        }
        for dev, entry in devices.items()
        if dev not in in_use and not _device_is_stale(entry, now)
    ]
    out.sort(key=lambda item: str(item["last_used_at"]), reverse=True)
    return out


# =============================================================================
# Two-step sign-in (TOTP) and backup codes
# =============================================================================

TOTP_ISSUER = "BIND"
TOTP_SETUP_MINUTES = 15  # a started set-up must be confirmed within this time
TOTP_VALID_WINDOW = 1  # also accept the code of the previous and next 30 s
PENDING_2FA_MINUTES = 5  # between a right password and the code at sign-in
BACKUP_CODE_COUNT = 10
# Crockford's base32 alphabet: no i, l, o or u. 10 characters = 50 bits.
_BACKUP_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
_BACKUP_TYPO_MAP = str.maketrans({"o": "0", "i": "1", "l": "1"})
_CODE_INPUT_MAX = 64
_TOTP_CODE_RE = re.compile(r"[0-9]{6}")


def totp_enabled(creds: dict[str, Any]) -> bool:
    totp = creds.get("totp")
    return isinstance(totp, dict) and totp.get("enabled") is True and bool(totp.get("secret"))


def backup_codes_left(creds: dict[str, Any]) -> int:
    totp = creds.get("totp")
    codes = totp.get("backup_codes") if isinstance(totp, dict) else None
    return len(codes) if isinstance(codes, list) else 0


def _backup_code_hash(normalised: str) -> str:
    return hashlib.sha256(normalised.encode("ascii")).hexdigest()


def _normalise_backup_code(code: str) -> str | None:
    """Lower case, without dashes and spaces, common look-alikes fixed; None if not one."""
    value = code.lower().replace("-", "").replace(" ", "").translate(_BACKUP_TYPO_MAP)
    if len(value) != 10 or any(ch not in _BACKUP_ALPHABET for ch in value):
        return None
    return value


def _new_backup_codes() -> tuple[list[str], list[str]]:
    """Ten new codes as shown (``xxxxx-xxxxx``) and as stored (SHA-256 of the normalised code)."""
    shown, stored = [], []
    for _ in range(BACKUP_CODE_COUNT):
        raw = "".join(secrets.choice(_BACKUP_ALPHABET) for _ in range(10))
        shown.append(f"{raw[:5]}-{raw[5:]}")
        stored.append(_backup_code_hash(raw))
    return shown, stored


def _matching_step(secret: str, code: str, last_step: Any) -> int | None:
    """The time step a TOTP code belongs to, if right and newer than ``last_step``."""
    digits = code.replace(" ", "")
    if not _TOTP_CODE_RE.fullmatch(digits):
        return None
    try:
        step = TOTP(secret).verify_and_get_timecode(
            digits, for_time=_now(), valid_window=TOTP_VALID_WINDOW
        )
    except (OTPVerificationError, ValueError):
        return None
    # A code is accepted once: never again, nor any older one.
    if type(last_step) is int and step <= last_step:
        return None
    return step


def _pending_setup_secret(totp: dict[str, Any]) -> str | None:
    secret = totp.get("pending_secret")
    started = _parse_time(totp.get("pending_at"))
    if not isinstance(secret, str) or not secret or started is None:
        return None
    age = _now() - started
    if age < timedelta(0) or age >= timedelta(minutes=TOTP_SETUP_MINUTES):
        return None
    return secret


def verify_second_factor(
    code: str,
    ip: str,
    *,
    device_id: str | None = None,
    purpose: str = "login",
    enabling: bool = False,
    keep_sid: str | None = None,
) -> AuthResult:
    """
    Check a TOTP code or a backup code; with ``enabling``, the code of a set-up.

    Turning two-step sign-in on also ends every session but ``keep_sid`` (the
    caller's) and forgets every trusted device but that session's, in the same
    write: a session or browser that got in with the password alone must not
    stay signed in. The result's ``binding`` is then the new one for the
    kept session.

    The lockout check, the code check, remembering the code's time step (so
    it cannot be used twice, also not by two requests at once), removing a
    used backup code and counting a wrong code all happen in one locked
    write. A wrong code counts toward the lockout like a wrong password, in
    the same bucket (the trusted device's, else the address's and the
    account-wide one). Nothing is cleared on success: the caller does that.
    """
    code = code if isinstance(code, str) else ""
    shown_codes, stored_codes = _new_backup_codes() if enabling else ([], [])
    events: dict[str, Any] = {}
    outcome: dict[str, Any] = {}

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        device = device_id if _is_trusted_device(creds, device_id) else None
        outcome["device"] = device
        minutes = _lock_state(creds, ip, device)
        if minutes is not None:
            outcome["locked"] = minutes
            return None
        totp = creds.get("totp")
        totp = dict(totp) if isinstance(totp, dict) else {"enabled": False}
        if enabling:
            secret = None if totp.get("enabled") else _pending_setup_secret(totp)
        else:
            secret = totp.get("secret") if totp_enabled(creds) else None
        if not secret:
            outcome["unavailable"] = True
            return None
        candidate = code.strip()[:_CODE_INPUT_MAX] if len(code) <= _CODE_INPUT_MAX else ""
        step = _matching_step(secret, candidate, None if enabling else totp.get("last_step"))
        if step is not None:
            if enabling:
                totp = {
                    "enabled": True,
                    "secret": secret,
                    "last_step": step,
                    "backup_codes": stored_codes,
                }
                outcome["ended"] = _end_other_sessions_in(creds, keep_sid)
                outcome["binding"] = session_version(creds) or ""
            else:
                totp["last_step"] = step
            creds["totp"] = totp
            outcome["ok"] = True
            return creds
        normalised = None if enabling else _normalise_backup_code(candidate)
        if normalised is not None:
            digest = _backup_code_hash(normalised)
            remaining = [c for c in totp.get("backup_codes", []) if isinstance(c, str)]
            for index, stored in enumerate(remaining):
                if hmac.compare_digest(stored, digest):
                    del remaining[index]
                    totp["backup_codes"] = remaining
                    creds["totp"] = totp
                    outcome["ok"] = True
                    outcome["backup_left"] = len(remaining)
                    events["username"] = creds.get("username", "unknown")
                    return creds
        _count_failure_in(creds, ip, device, events)
        outcome["wrong"] = True
        return creds

    if not _locked_update(_mutate):
        # Nothing could be checked and counted: the same answer for a right
        # and a wrong code.
        _report_not_writable()
        return AuthResult(ok=False, busy=True)
    device = outcome.get("device")
    if "locked" in outcome:
        return AuthResult(ok=False, locked=True, minutes=outcome["locked"])
    if outcome.get("unavailable"):
        return AuthResult(ok=False, unavailable=True)
    if outcome.get("ok"):
        if "backup_left" in outcome:
            log_security_event(
                "BACKUP_CODE_USED",
                events.get("username", "unknown"),
                ip,
                f"purpose={purpose} remaining={outcome['backup_left']}",
            )
        return AuthResult(
            ok=True,
            backup_codes=tuple(shown_codes),
            binding=outcome.get("binding", ""),
            ended=outcome.get("ended", (0, 0)),
        )
    _log_failure(events, "TOTP_FAILED", ip, f"purpose={purpose}", device)
    locked, minutes = is_account_locked(ip=ip or None, device_id=device)
    return AuthResult(ok=False, code_wrong=True, locked=locked, minutes=minutes)


def reauthenticate(
    password: str,
    code: str | None,
    ip: str,
    purpose: str,
    *,
    device_id: str | None = None,
) -> AuthResult:
    """
    A signed-in user proves it is them: the password, and the code when two-step
    sign-in is on.

    The one re-check used by the settings that weaken protection, the
    password change and the two-step sign-in settings. Missing input
    (``missing=True``) is refused without checking or counting anything.
    A wrong password or a wrong code counts toward the lockout. On success
    the client's failed attempts are cleared.
    """
    creds = load_credentials()
    if not creds:
        return AuthResult(ok=False)
    need_code = totp_enabled(creds)
    if not password or (need_code and not code):
        return AuthResult(ok=False, missing=True, totp_required=need_code)
    result = check_password(None, password, ip, device_id=device_id, purpose=purpose)
    if not result.ok:
        return replace(result, totp_required=need_code)
    # The record the password was checked against decides too: two-step
    # sign-in switched on between the two reads still needs the code.
    need_code = need_code or result.totp_required
    if need_code and not code:
        return AuthResult(ok=False, missing=True, totp_required=True)
    if need_code:
        second = verify_second_factor(code or "", ip, device_id=device_id, purpose=purpose)
        if not second.ok:
            return replace(second, totp_required=True)
    if not clear_failures(ip, device_id if _is_trusted_device(creds, device_id) else None):
        # Same answer as a wrong password that could not be counted.
        _report_not_writable()
        return AuthResult(ok=False, busy=True, totp_required=need_code)
    return replace(result, totp_required=need_code)


def begin_totp_setup() -> tuple[str, str] | None:
    """
    Start setting up two-step sign-in: a new secret, valid for 15 minutes.

    Returns (secret, otpauth URI) or None when it is already on or cannot be
    saved. The secret is only used once a code from it is confirmed
    (``verify_second_factor(..., enabling=True)``).
    """
    secret = _random_base32()
    names: list[str] = []

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        totp = creds.get("totp")
        totp = dict(totp) if isinstance(totp, dict) else {"enabled": False}
        if totp.get("enabled"):
            return None
        totp["pending_secret"] = secret
        totp["pending_at"] = _now_iso()
        creds["totp"] = totp
        names.append(str(creds.get("username", "")))
        return creds

    if not _locked_update(_mutate) or not names:
        return None
    uri = TOTP(secret).provisioning_uri(name=names[0], issuer_name=TOTP_ISSUER)
    return secret, uri


def disable_totp() -> bool:
    """Turn two-step sign-in off and forget its secret and backup codes."""
    done: list[bool] = []

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        if not totp_enabled(creds):
            return None
        creds["totp"] = {"enabled": False}
        done.append(True)
        return creds

    return _locked_update(_mutate) and bool(done)


def replace_backup_codes() -> list[str] | None:
    """Ten new backup codes replace all old ones; returns them, to be shown once."""
    shown, stored = _new_backup_codes()
    done: list[bool] = []

    def _mutate(creds: dict[str, Any]) -> dict[str, Any] | None:
        if not totp_enabled(creds):
            return None
        totp = dict(creds["totp"])
        totp["backup_codes"] = stored
        creds["totp"] = totp
        done.append(True)
        return creds

    if not _locked_update(_mutate) or not done:
        return None
    return shown


def new_pending_sign_in(binding: str, device_id: str | None) -> dict[str, Any]:
    """
    What the signed cookie holds between a right password and the code.

    It signs nobody in (it has no session id); ``pending_sign_in_valid``
    accepts it for 5 minutes, and only while the account's binding is
    unchanged.
    """
    return {"binding": binding, "at": _now().timestamp(), "device": device_id}


def pending_sign_in_valid(pending: Any, creds: dict[str, Any]) -> bool:
    if not isinstance(pending, dict) or not totp_enabled(creds):
        return False
    binding, started = pending.get("binding"), pending.get("at")
    current = session_version(creds)
    if not isinstance(binding, str) or current is None or not binding.isascii():
        return False
    if not hmac.compare_digest(binding, current):
        return False
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        return False
    age = _now().timestamp() - started
    return 0 <= age < PENDING_2FA_MINUTES * 60


# =============================================================================
# IP Allowlist
# =============================================================================

DEFAULT_ALLOWED_NETWORKS = [
    "127.0.0.0/8",  # Localhost
    "10.0.0.0/8",  # Class A private
    "172.16.0.0/12",  # Class B private
    "192.168.0.0/16",  # Class C private
]


def get_allowed_networks() -> list[str]:
    """
    Get list of allowed IP networks.

    BIND_ALLOWED_IPS accepts comma-separated CIDR notation, for example
    "192.168.1.0/24,10.0.0.0/8". It is read from the process environment first,
    then from config.env in the data folder, else the private-network defaults
    apply (see LiveConfig.get_admin).
    """
    env_networks = live_config.get_admin("BIND_ALLOWED_IPS")

    if env_networks:
        return [n.strip() for n in env_networks.split(",") if n.strip()]

    return DEFAULT_ALLOWED_NETWORKS


def is_ip_allowed(ip_str: str) -> bool:
    """
    Check if an IP address is in the allowed networks.

    Args:
        ip_str: IP address as string (e.g., "192.168.1.100")

    Returns:
        True if IP is in an allowed network, False otherwise.
    """
    try:
        client_ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    for network_str in get_allowed_networks():
        try:
            network = ipaddress.ip_network(network_str, strict=False)
            if client_ip in network:
                return True
        except ValueError:
            continue

    return False


DEFAULT_TRUSTED_PROXIES = "127.0.0.1/32,::1/128"

# Module-level parse cache for BIND_TRUSTED_PROXIES. Parsing CIDRs on every
# request is wasteful, but the env var can change between requests (tests,
# config reloads), so the cache is keyed on the raw string and invalidated
# whenever that string changes.
_TRUSTED_PROXY_CACHE_KEY: str | None = None
_TRUSTED_PROXY_NETS: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []


def get_trusted_proxy_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """
    Parse the trusted-proxy CIDR set.

    Read from BIND_TRUSTED_PROXIES (comma-separated CIDRs) at request time:
    process environment first, then config.env (see LiveConfig.get_admin),
    mirroring how BIND_ALLOWED_IPS is read. Default
    "127.0.0.1/32,::1/128" exactly preserves the historical loopback-only
    trust behaviour when the variable is unset. Unparseable entries are
    skipped. Results are cached per raw value to avoid re-parsing on every
    request.
    """
    global _TRUSTED_PROXY_CACHE_KEY, _TRUSTED_PROXY_NETS

    raw = live_config.get_admin("BIND_TRUSTED_PROXIES") or DEFAULT_TRUSTED_PROXIES
    if raw == _TRUSTED_PROXY_CACHE_KEY:
        return _TRUSTED_PROXY_NETS

    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            nets.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue

    _TRUSTED_PROXY_CACHE_KEY = raw
    _TRUSTED_PROXY_NETS = nets
    return nets


def is_trusted_proxy(ip_str: str) -> bool:
    """True if ``ip_str`` is an address in ``BIND_TRUSTED_PROXIES``."""
    return _is_trusted_proxy(ip_str)


def _is_trusted_proxy(ip_str: str) -> bool:
    """Return True if ip_str parses and falls inside the trusted-proxy set."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(ip in net for net in get_trusted_proxy_networks())


# Where a proxy in another container or on the home network would sit
# (RFC 1918 and IPv6 unique-local). Loopback is deliberately not listed.
_PRIVATE_PEER_NETWORKS = [
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
]


def _warn_if_untrusted_proxy(peer: str, req: Any) -> None:
    """
    Warn once per process when a private peer sends X-Forwarded-For but is not
    a trusted proxy. The header is ignored (it could be forged), so every
    visitor looks like the proxy; saying so beats failing silently.
    """
    global _proxy_warning_logged
    if _proxy_warning_logged or not req.headers.get("X-Forwarded-For"):
        return
    address = ipaddress.ip_address(peer)
    if not any(address in net for net in _PRIVATE_PEER_NETWORKS):
        return
    with _PROXY_WARNING_LOCK:
        if _proxy_warning_logged:
            return
        _proxy_warning_logged = True
    security_logger.warning(
        "A reverse proxy seems to be in front of BIND, but its address %s is not listed "
        "in BIND_TRUSTED_PROXIES. Until it is, BIND cannot tell visitors apart: the IP "
        "allowlist cannot work and every visitor shares one sign-in lockout. "
        "See docs/CONFIGURATION.md.",
        peer,
    )


def get_client_ip(req: Any) -> str:
    """
    Extract the real client IP using rightmost-untrusted XFF parsing.

    The direct TCP peer (``req.remote_addr``) is checked against the
    configurable trusted-proxy set (``BIND_TRUSTED_PROXIES``):

    - If the peer is NOT trusted, it is the client and is returned verbatim;
      X-Forwarded-For is ignored (an untrusted peer can forge it).
    - If the peer IS trusted, the chain ``[XFF entries..., peer]`` is walked
      from the right, skipping every address inside the trusted set. The
      first untrusted address encountered is the real client.
    - If the entire chain is trusted (or XFF is empty), the leftmost XFF
      entry is returned if present, else the peer.

    Malformed XFF entries: if an unparseable token is reached during the
    right-to-left walk, the walk stops and that token is returned verbatim.
    This is safe because ``is_ip_allowed`` returns False for any unparseable
    input, so the request is denied (fail-closed) and the audit log records
    exactly what the upstream sent rather than silently skipping it (which
    could let a forged entry hide behind a malformed one).
    """
    if req is None:
        return "0.0.0.0"

    peer = (req.remote_addr or "0.0.0.0").strip()
    try:
        ipaddress.ip_address(peer)
    except ValueError:
        return "0.0.0.0"

    # Untrusted direct peer: it is the client; never trust its XFF.
    if not _is_trusted_proxy(peer):
        _warn_if_untrusted_proxy(peer, req)
        return peer

    forwarded = req.headers.get("X-Forwarded-For", "") or ""
    xff_entries = [e.strip() for e in forwarded.split(",") if e.strip()]

    # Chain is [client, ...proxies, peer]; peer is appended as the final hop.
    chain = xff_entries + [peer]

    # Walk from the right, skipping trusted hops.
    for hop in reversed(chain):
        if _is_trusted_proxy(hop):
            continue
        # First untrusted hop (or a malformed/unparseable token) — return it
        # verbatim. is_ip_allowed denies unparseable input, so this is safe.
        return hop

    # Entire chain trusted: prefer the leftmost XFF entry, else the peer.
    if xff_entries:
        return xff_entries[0]
    return peer


# Longest request path written to the security log.
LOGGED_PATH_MAX = 128


def logged_path(path: str) -> str:
    """A request path as written to the security log: at most LOGGED_PATH_MAX characters."""
    return path[:LOGGED_PATH_MAX]


def _should_log_blocked_ip(client_ip: str) -> bool:
    return should_log_event("IP_BLOCKED", client_ip)


def should_log_event(event: str, client_ip: str) -> bool:
    """
    True when this event from this address may be written now.

    One line per address per minute per event type, for events any client
    allowed by the IP filter can cause at will.
    """
    # Malformed forwarded addresses can be arbitrary strings. Bound both
    # entry count and key length without changing the actual allowlist check.
    key = (event, client_ip[:128])
    with _IP_BLOCKED_CACHE_LOCK:
        now = time.monotonic()
        last = _IP_BLOCKED_LAST_LOG.get(key)
        if last is not None and now - last < _IP_BLOCKED_RATE_LIMIT_SECS:
            return False
        if last is not None:
            del _IP_BLOCKED_LAST_LOG[key]
        elif len(_IP_BLOCKED_LAST_LOG) >= _IP_BLOCKED_CACHE_LIMIT:
            del _IP_BLOCKED_LAST_LOG[next(iter(_IP_BLOCKED_LAST_LOG))]
        _IP_BLOCKED_LAST_LOG[key] = now
    return True


# Any of these means that a proxy passed the request on, so it came from a
# visitor even when the proxy runs on this machine.
_PROXY_HEADERS = (
    "X-Forwarded-For",
    "X-Forwarded-Host",
    "X-Forwarded-Proto",
    "X-Real-IP",
    "Forwarded",
    "CF-Connecting-IP",
    "Via",
)


def _is_own_health_check(req: Any) -> bool:
    """True for the container asking its own web server for ``/health``.

    The image's health check connects from inside the container, so an address
    list without loopback would make a working container look broken.
    """
    if req.path != "/health" or any(name in req.headers for name in _PROXY_HEADERS):
        return False
    try:
        return ipaddress.ip_address(req.remote_addr or "").is_loopback
    except ValueError:
        return False


def ip_allowlist_middleware(app: Flask, config: LiveConfig | None = None) -> None:
    """
    Register IP allowlist check as Flask before_request handler.

    BIND_IP_FILTER is read live per request (SEC-2): setting it to 'false'
    via the Settings UI disables filtering within seconds, no restart.

    Args:
        app: Flask app to register the handler on.
        config: LiveConfig to read flags through; the caller may inject its
            own instance (rss_server does). Defaults to this module's.
    """
    cfg = config if config is not None else live_config

    @app.before_request
    def check_ip_allowlist() -> Response | None:
        if not cfg.get_bool("BIND_IP_FILTER") or _is_own_health_check(request):
            return None

        client_ip = get_client_ip(request)

        if not is_ip_allowed(client_ip):
            if _should_log_blocked_ip(client_ip):
                log_security_event(
                    "IP_BLOCKED", "-", client_ip, f"path={logged_path(request.path)}"
                )
            message = f"Access denied. Your IP ({client_ip}) is not in the allowlist."
            if live_config.problem() is not None:
                message += (
                    " BIND cannot read its settings file, so it admits only addresses that it "
                    "already knew as allowed. The container log says what is wrong."
                )
            return Response(
                message,
                status=403,
                mimetype="text/plain",
            )

        return None
