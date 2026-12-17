"""Management commands entry point.

Every module that offers commands is registered here, explicitly, like routers in
``main.py``.

Usage: ``uv run python -m app.cli <command> [options]``
Example: ``uv run python -m app.cli create-workspace --help``
"""

import argparse
import asyncio
import sys
from collections.abc import Callable, Coroutine, Sequence
from pathlib import Path
from typing import Any

from app import api_contract
from app import models as _models  # noqa: F401  (loads every model; see app/models.py)
from app.chatbot import cli as chatbot_cli
from app.modules.identity import cli as identity_cli
from app.modules.workspaces import cli as workspaces_cli
from app.setup import TerminalConsole, run
from app.shared.errors import AppError

type Handler = Callable[[argparse.Namespace], Coroutine[Any, Any, str]]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli", description="MicroHub management commands")
    subparsers = parser.add_subparsers(required=True, dest="command")

    setup = subparsers.add_parser("setup", help="Check and prepare the local environment")
    setup.set_defaults(handler=_setup)

    export = subparsers.add_parser(
        "export-contracts", help="Write the API contracts for the frontends into contracts/"
    )
    export.add_argument("--dir", type=Path, default=api_contract.CONTRACTS_DIR)
    export.add_argument(
        "--check", action="store_true", help="Change nothing: fail if the files are out of date"
    )
    export.set_defaults(handler=_export_contracts)

    identity_cli.register(subparsers)
    workspaces_cli.register(subparsers)
    chatbot_cli.register(subparsers)

    return parser


async def _setup(args: argparse.Namespace) -> str:
    raise SystemExit(await run(Path.cwd(), TerminalConsole()))


async def _export_contracts(args: argparse.Namespace) -> str:
    if args.check:
        stale = api_contract.stale_files(args.dir)
        if stale:
            raise api_contract.ContractsStaleError(
                f"Out of date: {', '.join(stale)}. Run: uv run python -m app.cli export-contracts"
            )
        return "The contracts are up to date."
    written = api_contract.write(args.dir)
    return f"Wrote {', '.join(written)} in {args.dir}"


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler: Handler = args.handler
    try:
        print(asyncio.run(handler(args)))
    except AppError as error:
        print(f"Error [{error.code}]: {error.message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
