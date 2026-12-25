"""The one-time code that first-run setup asks for.

The image's entrypoint runs this module at every start, until an account
exists:

    BIND_SETUP_CODE_HASH=$(python -m src.setup_code)

The code itself goes to standard error, which is the container log, and
nowhere else. Standard output carries only its hash, which the entrypoint
hands to the web server. BIND never stores the code, so no page, API answer or
file can repeat it, and a restart replaces it.

A code has 60 random bits, which is what stops guessing. Because of that a
right code is always accepted, whatever anyone typed before: a limit that also
refused the right code would let any device (or a web page opened at home)
lock the owner out of setup. Wrong codes are limited per address.
"""

import hashlib
import hmac
import os
import secrets
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from threading import Lock

from src.config_manager import LiveConfig
from src.security import is_setup_complete

HASH_VARIABLE = "BIND_SETUP_CODE_HASH"
# Without I, L, O and U, which are easily misread.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_MISREAD = str.maketrans("OIL", "011")
_LENGTH = 12

WRONG_LIMIT = 5
WRONG_WINDOW_SECONDS = 15 * 60
_ADDRESS_LIMIT = 4096


def new_code() -> str:
    """A new code in the form ``XXXX-XXXX-XXXX``."""
    code = "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))
    return "-".join(code[i : i + 4] for i in range(0, _LENGTH, 4))


def code_hash(code: str) -> str:
    """The hash of a code, however it was typed (case, spaces, dashes, O for 0)."""
    plain = "".join(ch for ch in code[:64].upper() if ch.isascii() and ch.isalnum())
    return hashlib.sha256(plain.translate(_MISREAD).encode("ascii")).hexdigest()


def code_available() -> bool:
    """False when BIND was started without a code, for example outside the image."""
    return bool(os.environ.get(HASH_VARIABLE))


def code_is_right(code: str) -> bool:
    expected = os.environ.get(HASH_VARIABLE, "")
    return bool(expected) and hmac.compare_digest(code_hash(code), expected)


class WrongCodes:
    """Counts wrong codes per address, in memory: a restart clears them."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = Lock()
        self._seen: dict[str, tuple[int, float]] = {}

    def too_many(self, address: str) -> bool:
        """Count one more wrong code; True when the address is over its limit."""
        address = address[:128]
        with self._lock:
            now = self._clock()
            count, since = self._seen.pop(address, (0, now))
            if now - since >= WRONG_WINDOW_SECONDS:
                count, since = 0, now
            if len(self._seen) >= _ADDRESS_LIMIT:
                del self._seen[next(iter(self._seen))]
            self._seen[address] = (count + 1, since)
            return count >= WRONG_LIMIT


def archived_items(db_path: str) -> int | None:
    """Items in an existing archive, 0 without one, None when it cannot be read."""
    path = Path(db_path)
    if not path.exists():
        return 0
    try:
        connection = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            return int(connection.execute("SELECT COUNT(*) FROM magnets").fetchone()[0])
        finally:
            connection.close()
    except sqlite3.Error:
        return None


def notice(code: str, sign_in_on: bool, items: int | None) -> str:
    """What the log says while no account exists."""
    lines = [
        "BIND: ============================================================",
        "BIND: no administrator account yet.",
        f"BIND:     Setup code: {code}",
    ]
    if sign_in_on:
        lines += [
            "BIND: Open the web page (port 5050) and create the account with this code.",
            "BIND: Until then BIND collects nothing and does not contact the source site.",
        ]
    else:
        lines += [
            "BIND: Sign-in is turned off (BIND_AUTH_ENABLED=false), so BIND works without an",
            "BIND: account, and everyone who can reach the web page controls it. The code is",
            "BIND: only needed to create an account, for example before turning sign-in on.",
        ]
    lines.append("BIND: Every start prints a new code. Only the newest one works.")
    if items != 0:
        count = f"{items} item" if items == 1 else f"{items} items"
        found = "an existing archive" if items is None else f"an existing archive with {count}"
        lines += [
            f"BIND: Found {found}. It is kept, and setup does not change it.",
            "BIND: Versions 2.2.0 and older kept the account and the settings outside the data",
            "BIND: folder. If you still have that container, you can copy them over instead of",
            "BIND: running setup; otherwise check your settings (such as a proxy) after setup.",
            "BIND: See docs/MIGRATION.md, 'From a Docker container of version 2.2.0 or older'.",
        ]
    lines.append("BIND: ============================================================")
    return "\n".join(lines)


def main() -> int:
    if is_setup_complete():
        return 0
    config = LiveConfig()
    code = new_code()
    items = archived_items(config.get("BIND_DB_PATH"))
    print(notice(code, config.get_bool("BIND_AUTH_ENABLED"), items), file=sys.stderr, flush=True)
    print(code_hash(code))
    return 0


if __name__ == "__main__":
    sys.exit(main())
