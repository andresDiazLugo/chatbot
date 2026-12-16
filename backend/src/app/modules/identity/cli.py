"""Management commands for identity.

``set-password`` is how an owner created by ``create-workspace`` gets a password. The
password is read with ``getpass`` (never from arguments or the environment, so it stays out
of the shell history and the process list) and follows the same rules as the HTTP API.
"""

import argparse
import getpass

from app.modules.identity import contract
from app.shared.database import get_session_factory
from app.shared.errors import AppError


class PasswordMismatchError(AppError):
    code = "password_mismatch"


def register(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    parser = subparsers.add_parser(
        "set-password", help="Set a user's password (also verifies the email, revokes sessions)"
    )
    parser.add_argument("--email", required=True)
    parser.set_defaults(handler=set_password)


async def set_password(args: argparse.Namespace) -> str:
    password = getpass.getpass("New password: ")
    if getpass.getpass("Repeat the password: ") != password:
        raise PasswordMismatchError("Passwords do not match")
    async with get_session_factory()() as session:
        await contract.set_password_as_admin(session, args.email, password)
    return f"Password set for {contract.normalize_email(args.email)}."
