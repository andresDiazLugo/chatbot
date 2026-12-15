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
from typing import Any

from app import models as _models  # noqa: F401  (loads every model; see app/models.py)
from app.chatbot import cli as chatbot_cli
from app.modules.workspaces import cli as workspaces_cli
from app.shared.errors import AppError

type Handler = Callable[[argparse.Namespace], Coroutine[Any, Any, str]]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli", description="MicroHub management commands")
    subparsers = parser.add_subparsers(required=True, dest="command")

    workspaces_cli.register(subparsers)
    chatbot_cli.register(subparsers)

    return parser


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
