"""Management commands for workspaces.

There is no admin HTTP API until authentication exists; these commands are the way to
create tenants for the MVP.
"""

import argparse

from app.modules.workspaces import contract
from app.shared.database import get_session_factory


def register(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    parser = subparsers.add_parser("create-workspace", help="Create a workspace and its owner")
    parser.add_argument("--name", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument(
        "--timezone", required=True, help="IANA name, e.g. America/Argentina/Buenos_Aires"
    )
    parser.add_argument("--locale", default="es-AR")
    parser.add_argument("--currency", default="ARS")
    parser.add_argument("--owner-name", required=True)
    parser.add_argument("--owner-email")
    parser.set_defaults(handler=create_workspace)


async def create_workspace(args: argparse.Namespace) -> str:
    data = contract.CreateWorkspace(
        name=args.name,
        slug=args.slug,
        timezone=args.timezone,
        locale=args.locale,
        currency=args.currency,
        owner_display_name=args.owner_name,
        owner_email=args.owner_email,
    )
    async with get_session_factory()() as session:
        created = await contract.create_workspace_with_owner(session, data)
        await session.commit()
    return f"Workspace {created.workspace.slug} created: {created.workspace.id}"
