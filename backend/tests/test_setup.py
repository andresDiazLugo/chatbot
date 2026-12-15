"""The guided setup command. Unit tests use a temporary folder; integration tests use a
throwaway database on the local PostgreSQL server."""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from app import setup
from app.setup import DatabaseStatus

SERVER = os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://microhub:microhub@localhost:5433/microhub"
).rsplit("/", 1)[0]


class Console:
    """Scripted answers; records everything printed."""

    def __init__(self, *answers: str) -> None:
        self.answers: Iterator[str] = iter(answers)
        self.lines: list[str] = []

    def ask(self, question: str, default: str = "") -> str:
        self.lines.append(f"? {question}")
        answer = next(self.answers)
        return answer or default

    def say(self, line: str) -> None:
        self.lines.append(line)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@pytest.fixture(autouse=True)
def only_the_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    # Environment variables win over .env; these tests must read only the file.
    for name in ("DATABASE_URL", "ENVIRONMENT", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)


class FakeMachine:
    """A machine with the given tools; commands in ``failing`` fail, others succeed."""

    def __init__(
        self,
        system: str = "Darwin",
        tools: frozenset[str] = frozenset({"docker", "cloudflared"}),
        failing: frozenset[str] = frozenset(),
    ) -> None:
        self._system = system
        self.tools = tools
        self.failing = failing
        self.commands: list[tuple[tuple[str, ...], Path | None]] = []

    def system(self) -> str:
        return self._system

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.tools else None

    def succeeds(self, args: list[str], cwd: Path | None = None) -> bool:
        self.commands.append((tuple(args), cwd))
        return " ".join(args) not in self.failing


def env_file(folder: Path, url: str) -> None:
    (folder / ".env").write_text(f"ENVIRONMENT=local\nDATABASE_URL={url}\n")


# --- .env -------------------------------------------------------------------------


async def test_missing_env_file_is_created_from_the_template(tmp_path: Path) -> None:
    console = Console("y")

    ok = setup.ensure_env_file(tmp_path, console)

    content = (tmp_path / ".env").read_text()
    assert ok
    assert "DATABASE_URL=postgresql+asyncpg://microhub:microhub@localhost:5433/microhub" in content
    assert "\nOPENAI_API_KEY=" not in content  # optional keys stay commented out
    assert "# OPENAI_API_KEY=" in content


async def test_declining_to_create_the_env_file_stops_with_a_hint(tmp_path: Path) -> None:
    console = Console("n")

    ok = setup.ensure_env_file(tmp_path, console)

    assert not ok
    assert not (tmp_path / ".env").exists()
    assert "DATABASE_URL" in console.text


async def test_an_existing_env_file_is_never_overwritten(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("DATABASE_URL=postgresql+asyncpg://me:pw@db:5432/mine\n")

    assert setup.ensure_env_file(tmp_path, Console())
    assert (
        tmp_path / ".env"
    ).read_text() == "DATABASE_URL=postgresql+asyncpg://me:pw@db:5432/mine\n"


async def test_invalid_settings_name_the_bad_variable(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("DATABASE_URL=not-a-url\n")
    console = Console()

    assert setup.load_settings(tmp_path, console) is None
    assert "DATABASE_URL" in console.text


async def test_failed_setup_exits_with_an_error(tmp_path: Path) -> None:
    assert await setup.run(tmp_path, Console("", "n"), FakeMachine()) == 1


# --- operating system and tools ---------------------------------------------------


@pytest.mark.parametrize(
    ("system", "expected"),
    [
        ("Darwin", setup.OperatingSystem.MACOS),
        ("Windows", setup.OperatingSystem.WINDOWS),
        ("Linux", setup.OperatingSystem.LINUX),
    ],
)
def test_the_detected_system_is_the_default_answer(
    system: str, expected: setup.OperatingSystem
) -> None:
    console = Console("")

    assert setup.ask_operating_system(console, FakeMachine(system)) is expected
    assert f"[{expected}]" in console.text or expected in console.lines[0]


def test_an_unknown_system_is_asked_again() -> None:
    console = Console("amiga", "linux")

    assert setup.ask_operating_system(console, FakeMachine()) is setup.OperatingSystem.LINUX
    assert sum(line.startswith("?") for line in console.lines) == 2


def test_all_tools_present_pass() -> None:
    console = Console()

    assert setup.check_tools(setup.OperatingSystem.MACOS, console, FakeMachine())
    assert "✓ Docker" in console.text
    assert "✓ Docker is running" in console.text


@pytest.mark.parametrize(
    ("system", "hint"),
    [
        (setup.OperatingSystem.WINDOWS, "winget install Docker.DockerDesktop"),
        (setup.OperatingSystem.MACOS, "brew install --cask docker-desktop"),
        (setup.OperatingSystem.LINUX, "https://docs.docker.com/engine/install/"),
    ],
)
def test_missing_docker_shows_how_to_install_it_on_that_system(
    system: setup.OperatingSystem, hint: str
) -> None:
    console = Console()

    assert not setup.check_tools(system, console, FakeMachine(tools=frozenset()))
    assert "✗ Docker is not installed" in console.text
    assert hint in console.text


@pytest.mark.parametrize(
    ("system", "hint"),
    [
        (setup.OperatingSystem.MACOS, "Open Docker Desktop"),
        (setup.OperatingSystem.LINUX, "sudo systemctl start docker"),
    ],
)
def test_docker_not_running_is_reported(system: setup.OperatingSystem, hint: str) -> None:
    console = Console()
    machine = FakeMachine(failing=frozenset({"docker info"}))

    assert not setup.check_tools(system, console, machine)
    assert hint in console.text


def test_missing_compose_is_reported() -> None:
    console = Console()
    machine = FakeMachine(failing=frozenset({"docker compose version"}))

    assert not setup.check_tools(setup.OperatingSystem.LINUX, console, machine)
    assert "docker-compose-plugin" in console.text


def test_missing_optional_tools_only_warn() -> None:
    console = Console()

    assert setup.check_tools(
        setup.OperatingSystem.WINDOWS, console, FakeMachine(tools=frozenset({"docker"}))
    )
    assert "cloudflared" in console.text
    assert "winget install --id Cloudflare.cloudflared" in console.text


async def test_missing_required_tools_stop_before_touching_anything(tmp_path: Path) -> None:
    console = Console("windows")

    assert await setup.run(tmp_path, console, FakeMachine(tools=frozenset())) == 1
    assert not (tmp_path / ".env").exists()


# --- database ---------------------------------------------------------------------


@pytest.fixture
async def database_name() -> AsyncIterator[str]:
    name = f"setup_{uuid4().hex[:10]}"
    yield name
    admin = await asyncpg.connect(SERVER.replace("+asyncpg", "") + "/postgres")
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await admin.close()


@pytest.mark.integration
async def test_database_status_is_detected(database_name: str) -> None:
    assert await setup.database_status(f"{SERVER}/microhub") is DatabaseStatus.OK
    assert await setup.database_status(f"{SERVER}/{database_name}") is DatabaseStatus.MISSING
    wrong_password = SERVER.replace("microhub:microhub@", "microhub:wrong@")
    assert await setup.database_status(f"{wrong_password}/microhub") is DatabaseStatus.AUTH_FAILED
    unreachable = "postgresql+asyncpg://microhub:microhub@127.0.0.1:1/microhub"
    assert await setup.database_status(unreachable) is DatabaseStatus.UNREACHABLE


@pytest.mark.integration
async def test_full_setup_on_a_new_database_then_a_second_run_finds_it_ready(
    tmp_path: Path, database_name: str
) -> None:
    env_file(tmp_path, f"{SERVER}/{database_name}")
    first = Console(
        "",  # operating system (detected)
        "y",  # create the database
        "y",  # apply migrations
        "y",  # create a first workspace
        "Mi Negocio",  # workspace name
        "mi-negocio",  # slug
        "",  # timezone (default)
        "Gabriel",  # owner
        "",  # chatbot name (default)
        "",  # instructions (default)
    )

    assert await setup.run(tmp_path, first, FakeMachine()) == 0

    second = Console("")
    assert await setup.run(tmp_path, second, FakeMachine()) == 0
    assert [line for line in second.lines if line.startswith("?")] == [
        "? Operating system (windows, macos, linux)"
    ]  # nothing else left to ask
    connection = await asyncpg.connect(f"{SERVER.replace('+asyncpg', '')}/{database_name}")
    try:
        assert await connection.fetchval("select slug from workspaces") == "mi-negocio"
        assert await connection.fetchval("select status from chatbots") == "ACTIVE"
    finally:
        await connection.close()


@pytest.mark.integration
async def test_unreachable_server_stops_with_a_hint(tmp_path: Path) -> None:
    env_file(tmp_path, "postgresql+asyncpg://microhub:microhub@127.0.0.1:1/microhub")
    console = Console("", "n")  # do not start the container

    assert await setup.run(tmp_path, console, FakeMachine()) == 1
    assert "docker compose up -d postgres" in console.text


@pytest.mark.integration
async def test_postgres_can_be_started_from_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup, "POSTGRES_START_TIMEOUT_SECONDS", 0.2)
    env_file(tmp_path, "postgresql+asyncpg://microhub:microhub@127.0.0.1:1/microhub")
    machine = FakeMachine()
    console = Console("", "y")

    assert await setup.run(tmp_path, console, machine) == 1  # never became reachable here
    assert (("docker", "compose", "up", "-d", "postgres"), setup.REPOSITORY_DIR) in machine.commands
    assert "did not start" in console.text
