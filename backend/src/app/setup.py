"""Guided local setup: ``uv run python -m app.cli setup`` (run it inside ``backend/``).

Checks each prerequisite in order and stops at the first problem with the next step to
take. It asks before changing anything: creating ``.env``, creating the database,
applying migrations, and adding a first workspace and chatbot.
"""

import asyncio
import re
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import asyncpg
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings

BACKEND_DIR = Path(__file__).resolve().parents[2]

ENV_TEMPLATE = """\
# Local settings, created by `uv run python -m app.cli setup`. Never commit this file.
ENVIRONMENT=local
DATABASE_URL=postgresql+asyncpg://microhub:microhub@localhost:5433/microhub

# Optional: the AI agent (docs/decisions/0009-llm-provider.md). Without a key,
# free-text messages get a placeholder reply.
# OPENAI_API_KEY=

# Optional: the WhatsApp webhook (see README). Without them, the webhook answers 503.
# WHATSAPP_APP_SECRET=
# WHATSAPP_VERIFY_TOKEN=
# WHATSAPP_ACCESS_TOKEN=
"""

DEFAULT_TIMEZONE = "America/Argentina/Buenos_Aires"
DEFAULT_INSTRUCTIONS = "Sos un asistente amable. Respondé corto y en español."
_DATABASE_NAME = re.compile(r"^[A-Za-z0-9_]{1,63}$")


class Console(Protocol):
    def ask(self, question: str, default: str = "") -> str: ...
    def say(self, line: str) -> None: ...


class TerminalConsole:
    def ask(self, question: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        try:
            return input(f"? {question}{suffix}: ").strip() or default
        except (EOFError, KeyboardInterrupt):
            raise SystemExit("\nSetup cancelled.") from None

    def say(self, line: str) -> None:
        print(line)


class DatabaseStatus(StrEnum):
    OK = "OK"
    MISSING = "MISSING"
    AUTH_FAILED = "AUTH_FAILED"
    UNREACHABLE = "UNREACHABLE"


def _yes(console: Console, question: str) -> bool:
    return console.ask(f"{question} (y/n)", "y").lower().startswith(("y", "s"))


def _plain_dsn(url: str) -> str:
    """asyncpg wants ``postgresql://``; SQLAlchemy uses ``postgresql+asyncpg://``."""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _split(url: str) -> tuple[str, str]:
    server, name = url.rsplit("/", 1)
    return server, name.split("?", 1)[0]


# --- steps --------------------------------------------------------------------------


def ensure_env_file(directory: Path, console: Console) -> bool:
    path = directory / ".env"
    if path.exists():
        console.say(f"✓ {path.name} found")
        return True
    if not _yes(console, f"There is no .env in {directory}. Create one with local defaults?"):
        console.say("✗ Create .env with at least DATABASE_URL, then run setup again.")
        return False
    path.write_text(ENV_TEMPLATE)
    console.say("✓ .env created (edit it later to add OPENAI_API_KEY and WhatsApp values)")
    return True


def load_settings(directory: Path, console: Console) -> Settings | None:
    try:
        settings = Settings(_env_file=directory / ".env")
    except ValidationError as error:
        names = ", ".join(str(e["loc"][0]).upper() for e in error.errors())
        console.say(f"✗ Invalid or missing settings in .env: {names}")
        return None
    console.say("✓ settings are valid")
    return settings


async def database_status(url: str) -> DatabaseStatus:
    try:
        connection = await asyncpg.connect(_plain_dsn(url), timeout=5)
    except asyncpg.InvalidCatalogNameError:
        return DatabaseStatus.MISSING
    except (asyncpg.InvalidPasswordError, asyncpg.InvalidAuthorizationSpecificationError):
        return DatabaseStatus.AUTH_FAILED
    except (OSError, TimeoutError):
        return DatabaseStatus.UNREACHABLE
    await connection.close()
    return DatabaseStatus.OK


async def create_database(url: str) -> None:
    server, name = _split(url)
    if not _DATABASE_NAME.match(name):
        raise ValueError(f"Unsupported database name: {name!r}")
    admin = await asyncpg.connect(_plain_dsn(server) + "/postgres", timeout=5)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')  # name validated above
    finally:
        await admin.close()


def _alembic_config(url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


async def pending_migrations(url: str) -> bool:
    head = ScriptDirectory.from_config(_alembic_config(url)).get_current_head()
    connection = await asyncpg.connect(_plain_dsn(url), timeout=5)
    try:
        exists = await connection.fetchval("select to_regclass('alembic_version') is not null")
        current = (
            await connection.fetchval("select version_num from alembic_version") if exists else None
        )
    finally:
        await connection.close()
    return current != head


async def apply_migrations(url: str) -> None:
    # Alembic's env.py runs its own event loop, so it needs a thread of its own.
    await asyncio.to_thread(command.upgrade, _alembic_config(url), "head")


async def has_workspaces(url: str) -> bool:
    connection = await asyncpg.connect(_plain_dsn(url), timeout=5)
    try:
        return bool(await connection.fetchval("select exists (select 1 from workspaces)"))
    finally:
        await connection.close()


async def create_first_workspace(url: str, console: Console) -> None:
    from app import models as _models  # noqa: F401  (loads every model)
    from app.chatbot import contract as chatbots
    from app.chatbot.config import ChatbotConfig
    from app.modules.workspaces import contract as workspaces

    while True:
        name = console.ask("Workspace name", "Mi Negocio")
        try:
            data = workspaces.CreateWorkspace(
                name=name,
                slug=console.ask("Slug (lowercase, digits, dashes)", "mi-negocio"),
                timezone=console.ask("Timezone", DEFAULT_TIMEZONE),
                locale="es-AR",
                currency="ARS",
                owner_display_name=console.ask("Owner name", "Owner"),
            )
            break
        except ValidationError as error:
            console.say(f"✗ {error.errors()[0]['loc'][0]}: {error.errors()[0]['msg']}. Try again.")

    chatbot_name = console.ask("Chatbot name", "Asistente")
    instructions = console.ask("Chatbot instructions", DEFAULT_INSTRUCTIONS)

    engine = create_async_engine(url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            created = await workspaces.create_workspace_with_owner(session, data)
            workspace_id = created.workspace.id
            chatbot = await chatbots.create_chatbot(
                session,
                workspace_id,
                chatbots.CreateChatbot(
                    name=chatbot_name, config=ChatbotConfig(instructions=instructions)
                ),
            )
            await chatbots.publish_draft(session, workspace_id, chatbot.id)
            await session.commit()
    finally:
        await engine.dispose()
    console.say(
        f"✓ workspace {data.slug} ({workspace_id}) with chatbot {chatbot_name} ({chatbot.id})"
    )


# --- runner -------------------------------------------------------------------------


async def run(directory: Path, console: Console) -> int:
    """Run every check in order. Returns the exit code."""
    if not ensure_env_file(directory, console):
        return 1
    settings = load_settings(directory, console)
    if settings is None:
        return 1
    url = str(settings.database_url)
    server, name = _split(url)
    host = server.rsplit("@", 1)[-1]

    status = await database_status(url)
    if status is DatabaseStatus.UNREACHABLE:
        console.say(
            f"✗ Cannot reach PostgreSQL at {host}. Start it with: docker compose up -d postgres"
        )
        return 1
    if status is DatabaseStatus.AUTH_FAILED:
        console.say(f"✗ PostgreSQL at {host} rejected the user or password in DATABASE_URL.")
        return 1
    if status is DatabaseStatus.MISSING:
        if not _yes(console, f"Database {name} does not exist. Create it?"):
            console.say(f"✗ Create the database {name}, then run setup again.")
            return 1
        await create_database(url)
    console.say(f"✓ database {name} at {host}")

    if await pending_migrations(url):
        if not _yes(console, "The database schema is not up to date. Apply migrations?"):
            console.say("✗ Apply them with: uv run alembic upgrade head")
            return 1
        await apply_migrations(url)
    console.say("✓ migrations are up to date")

    if not await has_workspaces(url):
        if _yes(console, "The database is empty. Create a first workspace and chatbot?"):
            await create_first_workspace(url, console)
    else:
        console.say("✓ the database has data")

    console.say(
        "· OPENAI_API_KEY "
        + ("set" if settings.openai_api_key else "not set: the agent answers with a placeholder")
    )
    whatsapp = settings.whatsapp_app_secret and settings.whatsapp_verify_token
    console.say(
        "· WhatsApp " + ("configured" if whatsapp else "not configured: the webhook answers 503")
    )
    console.say("Ready. Start the API with: uv run uvicorn app.main:app --reload")
    return 0
