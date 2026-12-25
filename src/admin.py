"""
BIND admin command: fix the sign-in from the machine BIND runs on.

    python -m src.admin reset-password [--generate]
    python -m src.admin disable-2fa
    python -m src.admin sign-out-all
    python -m src.admin unlock

In the container: ``docker exec -it bind python -m src.admin <command>``.
Whoever can run this already controls the container and its data folder, so
nothing here asks for the old password or a code. Every command writes a line
to the security log (address ``local``), prints one sentence and exits 0, or
prints what went wrong and exits 1. Files it writes as root keep the owner
the app needs (see ``src.security._owner_for``).
"""

import argparse
import getpass
import secrets
import string
import sys
from collections.abc import Callable

from src import security

ADMIN_ADDRESS = "local"
GENERATED_LENGTH = 20
_GENERATED_ALPHABET = string.ascii_letters + string.digits

NO_ACCOUNT = (
    "No administrator account exists yet. Open the web page to create one; "
    "there is nothing to change."
)
UNREADABLE = (
    "The account file credentials.json cannot be read. "
    "See 'Cannot sign in and setup says it is already complete' in docs/TROUBLESHOOTING.md."
)
NOT_UPGRADED = (
    "The account file credentials.json is fine, but the upgrade from an older version of BIND "
    "could not be saved. Nothing was changed. Check that the data folder can be written to and "
    "that the disk is not full."
)
NOT_SAVED = "The account file could not be saved. Nothing was changed."
SIGN_IN_WINDOW = (
    f"You have {security.GLOBAL_LOCK_SUSPEND_MINUTES} minutes to sign in; "
    "a browser that has signed in keeps working after that."
)


class AdminError(Exception):
    """A failure to report in one sentence (exit status 1)."""


def _account() -> dict[str, object]:
    if not security.is_setup_complete():
        raise AdminError(NO_ACCOUNT)
    creds = security.load_credentials()
    if not creds:
        raise AdminError(NOT_UPGRADED if security.account_is_readable() else UNREADABLE)
    return creds


def _log(event: str, creds: dict[str, object], details: str = "") -> None:
    security.log_security_event(
        event, str(creds.get("username", "unknown")), ADMIN_ADDRESS, details
    )


def generate_password(username: str) -> str:
    """A random password of 20 letters and digits (about 119 bits) that meets the rules."""
    while True:
        candidate = "".join(secrets.choice(_GENERATED_ALPHABET) for _ in range(GENERATED_LENGTH))
        if security.validate_password(candidate, username)[0]:
            return candidate


def _ask_password(username: str) -> str:
    try:
        first = getpass.getpass("New password: ")
        valid, error = security.validate_password(first, username)
        if not valid:
            raise AdminError(error)
        second = getpass.getpass("Type it again: ")
    except (EOFError, KeyboardInterrupt) as exc:
        raise AdminError(
            "No password was entered. Run the command with 'docker exec -it', "
            "or add --generate to get a random password."
        ) from exc
    if first != second:
        raise AdminError("The two passwords do not match. Nothing was changed.")
    return first


def cmd_reset_password(args: argparse.Namespace) -> str:
    creds = _account()
    username = str(creds.get("username", ""))
    password = generate_password(username) if args.generate else _ask_password(username)
    ok, message = security.admin_reset_password(password)
    if not ok:
        raise AdminError(message)
    _log("ADMIN_RESET_PASSWORD", creds)
    if args.generate:
        # The only place the password is ever shown: once, on this terminal.
        print(f"New password for {username}: {password}")
        return (
            "The password was changed. Write it down now; it is not shown again. "
            "Every device was signed out. " + SIGN_IN_WINDOW
        )
    return f"The password for {username} was changed. Every device was signed out. " + (
        SIGN_IN_WINDOW
    )


def cmd_disable_2fa(args: argparse.Namespace) -> str:
    creds = _account()
    if not security.totp_enabled(creds):
        return "Two-step sign-in is already off. Nothing was changed."
    if not security.disable_totp():
        raise AdminError(NOT_SAVED)
    _log("ADMIN_DISABLE_2FA", creds)
    return "Two-step sign-in is off. Sign in with the password, then set it up again if you want."


def cmd_sign_out_all(args: argparse.Namespace) -> str:
    creds = _account()
    if not security.revoke_all_sessions():
        raise AdminError(NOT_SAVED)
    _log("ADMIN_SIGN_OUT_ALL", creds)
    return "Every device was signed out and no browser is remembered any more."


def cmd_unlock(args: argparse.Namespace) -> str:
    creds = _account()
    if not security.admin_unlock():
        raise AdminError(NOT_SAVED)
    _log("ADMIN_UNLOCK", creds)
    return (
        "All sign-in lockouts were cleared. Every address and device can try again. "
        + SIGN_IN_WINDOW
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.admin",
        description="Fix the BIND sign-in from the machine it runs on. "
        "In Docker: docker exec -it bind python -m src.admin COMMAND",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    reset = commands.add_parser(
        "reset-password",
        help="set a new password (signs out every device; two-step sign-in stays as it is)",
    )
    reset.add_argument(
        "--generate",
        action="store_true",
        help="make a random 20-character password and print it once",
    )
    reset.set_defaults(handler=cmd_reset_password)
    commands.add_parser("disable-2fa", help="turn two-step sign-in off").set_defaults(
        handler=cmd_disable_2fa
    )
    commands.add_parser(
        "sign-out-all", help="sign out every device and forget remembered browsers"
    ).set_defaults(handler=cmd_sign_out_all)
    commands.add_parser("unlock", help="clear every sign-in lockout").set_defaults(
        handler=cmd_unlock
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler: Callable[[argparse.Namespace], str] = args.handler
    try:
        print(handler(args))
    except AdminError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
