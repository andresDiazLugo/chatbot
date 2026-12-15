"""Guided local setup: ``uv run python -m app.cli setup`` (run it inside ``backend/``).

Asks for the operating system, checks the tools the backend needs (with install steps
for that system), then each prerequisite in order. It stops at the first problem with
the next step to take, and asks before changing anything: creating ``.env``, starting
the PostgreSQL container, creating the database, applying migrations, and adding a
first workspace and chatbot. uv itself cannot be checked here: this command runs on it.
"""

import asyncio
import http.client
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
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
REPOSITORY_DIR = BACKEND_DIR.parent  # where docker-compose.yml lives
POSTGRES_START_TIMEOUT_SECONDS = 30.0
MAILPIT_URL = "http://localhost:8025"  # Mailpit web UI, from docker-compose.yml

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

# Email: the defaults send to Mailpit (docker compose up -d mailpit; read the mail at
# http://localhost:8025). For a real SMTP server, set the host and credentials.
SMTP_HOST=localhost
SMTP_PORT=1025
SMTP_FROM="MicroHub <no-reply@microhub.local>"
SMTP_STARTTLS=false
# SMTP_USERNAME=
# SMTP_PASSWORD=

# The web dashboard: the base of the links in emails, and the origins allowed to call the API.
PUBLIC_WEB_URL=http://localhost:5173
WEB_ORIGINS=["http://localhost:5173"]
# TRUSTED_PROXY_IPS=[]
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


class Machine(Protocol):
    def system(self) -> str: ...
    def which(self, name: str) -> str | None: ...
    def succeeds(self, args: list[str], cwd: Path | None = None) -> bool: ...


class LocalMachine:
    def system(self) -> str:
        return platform.system()

    def which(self, name: str) -> str | None:
        return shutil.which(name)

    def succeeds(self, args: list[str], cwd: Path | None = None) -> bool:
        try:
            # Only fixed commands built in this module are run (docker ...).
            result = subprocess.run(  # noqa: S603
                args, cwd=cwd, capture_output=True, timeout=120, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0


class OperatingSystem(StrEnum):
    WINDOWS = "windows"
    MACOS = "macos"
    LINUX = "linux"


_DETECTED = {"Windows": OperatingSystem.WINDOWS, "Darwin": OperatingSystem.MACOS}

# How to fix each missing tool, per operating system.
_HINTS: dict[str, dict[OperatingSystem, str]] = {
    "docker": {
        OperatingSystem.WINDOWS: (
            "Install Docker Desktop: winget install Docker.DockerDesktop "
            "(or https://docs.docker.com/desktop/setup/install/windows-install/), then restart"
        ),
        OperatingSystem.MACOS: (
            "Install Docker Desktop: brew install --cask docker-desktop "
            "(or https://docs.docker.com/desktop/setup/install/mac-install/)"
        ),
        OperatingSystem.LINUX: (
            "Install Docker Engine: https://docs.docker.com/engine/install/ "
            "(Ubuntu/Debian: curl -fsSL https://get.docker.com | sh)"
        ),
    },
    "compose": {
        OperatingSystem.WINDOWS: "Update Docker Desktop: it includes Docker Compose",
        OperatingSystem.MACOS: "Update Docker Desktop: it includes Docker Compose",
        OperatingSystem.LINUX: (
            "sudo apt install docker-compose-plugin (or your distribution's package)"
        ),
    },
    "running": {
        OperatingSystem.WINDOWS: "Open Docker Desktop and wait until it says it is running",
        OperatingSystem.MACOS: "Open Docker Desktop and wait until it says it is running",
        OperatingSystem.LINUX: "sudo systemctl start docker (and add yourself to the docker group)",
    },
    "cloudflared": {
        OperatingSystem.WINDOWS: "winget install --id Cloudflare.cloudflared",
        OperatingSystem.MACOS: "brew install cloudflared",
        OperatingSystem.LINUX: (
            "https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/"
            "downloads/"
        ),
    },
}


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


def ask_operating_system(console: Console, machine: Machine) -> OperatingSystem:
    detected = _DETECTED.get(machine.system(), OperatingSystem.LINUX)
    while True:
        answer = console.ask("Operating system (windows, macos, linux)", detected.value)
        try:
            return OperatingSystem(answer.lower())
        except ValueError:
            console.say(f"✗ {answer!r} is not one of: windows, macos, linux")


def check_tools(system: OperatingSystem, console: Console, machine: Machine) -> bool:
    """Report each tool; ``False`` when a required one is missing."""
    version = ".".join(map(str, sys.version_info[:3]))
    console.say(f"✓ uv and Python {version}")
    ready = True

    def missing(problem: str, hint_key: str) -> None:
        nonlocal ready
        ready = False
        console.say(f"✗ {problem}\n    → {_HINTS[hint_key][system]}")

    if machine.which("docker") is None:
        missing("Docker is not installed", "docker")
    else:
        console.say("✓ Docker")
        if not machine.succeeds(["docker", "compose", "version"]):
            missing("Docker Compose is not available", "compose")
        else:
            console.say("✓ Docker Compose")
        if not machine.succeeds(["docker", "info"]):
            missing("Docker is installed but not running", "running")
        else:
            console.say("✓ Docker is running")

    if machine.which("cloudflared") is None:
        console.say(
            "· cloudflared is not installed (optional, only to receive WhatsApp locally)\n"
            f"    → {_HINTS['cloudflared'][system]}"
        )
    else:
        console.say("✓ cloudflared")
    if not ready:
        console.say("Install what is missing, then run setup again.")
    return ready


def mailpit_answers(url: str) -> bool:
    try:
        # Only the fixed local Mailpit URL is requested.
        with urllib.request.urlopen(url, timeout=3) as response:  # noqa: S310
            return bool(response.status == 200)
    except (OSError, http.client.HTTPException):
        # Something else on the port may answer with a non-HTTP reply.
        return False


def check_mailpit(console: Console) -> None:
    """Report whether Mailpit (development mail) answers. Informational: never stops setup."""
    if mailpit_answers(MAILPIT_URL):
        console.say("✓ Mailpit answers")
    else:
        console.say(
            "· Mailpit does not answer (needed to read verification and reset emails locally)\n"
            f"    → docker compose up -d mailpit, then open {MAILPIT_URL}"
        )


async def start_postgres(console: Console, machine: Machine, url: str) -> DatabaseStatus:
    console.say("Starting PostgreSQL (docker compose up -d postgres)...")
    if not machine.succeeds(["docker", "compose", "up", "-d", "postgres"], REPOSITORY_DIR):
        console.say(
            "✗ docker compose could not start PostgreSQL. Check: docker compose logs postgres"
        )
        return DatabaseStatus.UNREACHABLE
    waited = 0.0
    while True:
        status = await database_status(url)
        if status is not DatabaseStatus.UNREACHABLE or waited >= POSTGRES_START_TIMEOUT_SECONDS:
            break
        await asyncio.sleep(1)
        waited += 1
    if status is DatabaseStatus.UNREACHABLE:
        console.say(
            f"✗ PostgreSQL did not start in {POSTGRES_START_TIMEOUT_SECONDS:g} seconds. "
            "Check: docker compose logs postgres"
        )
    return status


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


async def run(directory: Path, console: Console, machine: Machine | None = None) -> int:
    """Run every check in order. Returns the exit code."""
    machine = machine or LocalMachine()
    system = ask_operating_system(console, machine)
    if not check_tools(system, console, machine):
        return 1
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
        if not _yes(console, f"PostgreSQL is not reachable at {host}. Start the container now?"):
            console.say(
                f"✗ Cannot reach PostgreSQL at {host}. "
                "Start it from the repository root with: docker compose up -d postgres"
            )
            return 1
        status = await start_postgres(console, machine, url)
        if status is DatabaseStatus.UNREACHABLE:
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
    check_mailpit(console)
    console.say("Ready. Start the API with: uv run uvicorn app.main:app --reload")
    return 0
