"""
Hide proxy passwords from the Settings page, and keep them when it saves.

``GET /api/settings`` shows ``scheme://user:********@host:port`` instead of
the stored password. When the page sends that value back, the stored
password of the stored entry with the same scheme, user, host and port is
put back. A masked entry with no such stored entry is refused, so a page can
never move a stored password to another host (where it could be read).
An entry whose password is put back is written with the stored entry's
scheme exactly as stored, so a value that differs only in letter case can
never turn into a different (refused, and echoed) entry with the password in.
"""

from collections.abc import Iterable

MASK = "********"
PROXY_KEYS = ("BIND_PROXY", "BIND_PROXIES")


def _split(entry: str) -> tuple[str, str, str | None, str] | None:
    """
    (scheme, user, password, host part) of a proxy entry; None without user info.

    Everything before the last ``@`` is the user info, so a password that
    itself contains ``@`` or ``/`` is still recognised as the password.
    The password is None when the user info has no ``:``.
    """
    scheme, sep, rest = entry.partition("://")
    if not sep:
        scheme, rest = "", entry
    userinfo, at, host = rest.rpartition("@")
    if not at:
        return None
    user, colon, password = userinfo.partition(":")
    return scheme, user, (password if colon else None), host


def _join(scheme: str, user: str, password: str, host: str) -> str:
    prefix = f"{scheme}://" if scheme else ""
    return f"{prefix}{user}:{password}@{host}"


def _entries(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def mask_proxies(value: str) -> str:
    """The value with every proxy password replaced by ``********``."""
    out = []
    for entry in _entries(value):
        parts = _split(entry)
        if parts is not None and parts[2] is not None:
            scheme, user, _, host = parts
            entry = _join(scheme, user, MASK, host)
        out.append(entry)
    return ",".join(out)


def _identity(scheme: str, user: str, host: str) -> tuple[str, str, str]:
    return scheme.lower(), user, host.lower()


def unmask_proxies(submitted: str, stored_values: Iterable[str]) -> tuple[str | None, str]:
    """
    Put the stored passwords back into a submitted proxy value.

    Returns (value, "") or (None, message) when a masked entry has no stored
    entry with the same scheme, user, host and port.
    """
    stored: dict[tuple[str, str, str], tuple[str, str]] = {}
    for value in stored_values:
        for entry in _entries(value):
            parts = _split(entry)
            if parts is not None and parts[2] is not None:
                stored.setdefault(_identity(parts[0], parts[1], parts[3]), (parts[0], parts[2]))
    out = []
    for entry in _entries(submitted):
        parts = _split(entry)
        if parts is not None and parts[2] == MASK:
            scheme, user, _, host = parts
            match = stored.get(_identity(scheme, user, host))
            if match is None:
                return None, (
                    f"The proxy password for {_join(scheme, user, MASK, host)} is hidden and "
                    "no saved password fits that address. Type the password again."
                )
            stored_scheme, password = match
            entry = _join(stored_scheme, user, password, host)
        out.append(entry)
    return ",".join(out), ""
