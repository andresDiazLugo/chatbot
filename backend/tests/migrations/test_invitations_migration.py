"""Integration tests for the workspace invitations migration."""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import asyncpg
import pytest
from alembic import command
from alembic.config import Config

from app.config import get_settings

pytestmark = pytest.mark.integration
PREVIOUS = "dae9f5ddc111"


def _url(db: str) -> str:
    return str(get_settings().database_url).rpartition("/")[0] + f"/{db}"


def _sql(db: str, statement: str, *args: Any) -> list[Any]:
    async def run() -> list[Any]:
        conn = await asyncpg.connect(_url(db).replace("+asyncpg", ""))
        try:
            return list(await conn.fetch(statement, *args))
        finally:
            await conn.close()

    return asyncio.run(run())


@pytest.fixture
def db() -> Iterator[tuple[str, Config]]:
    name = f"mig_{uuid.uuid4().hex[:12]}"
    _sql("postgres", f'CREATE DATABASE "{name}"')
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", _url(name))
    try:
        yield name, cfg
    finally:
        _sql("postgres", f'DROP DATABASE "{name}" WITH (FORCE)')


def _tables(name: str) -> set[str]:
    rows = _sql(
        name, "SELECT table_name FROM information_schema.tables WHERE table_schema='public'"
    )
    return {row["table_name"] for row in rows}


def _seed(name: str) -> tuple[uuid.UUID, uuid.UUID]:
    """A workspace and a user; returns their ids."""
    workspace_id, user_id = uuid.uuid4(), uuid.uuid4()
    _sql(
        name,
        "INSERT INTO workspaces(id, name, slug, type, timezone, locale, currency, plan_key, "
        "status) VALUES ($1, 'w', $2, 'BUSINESS', 'UTC', 'es-AR', 'ARS', 'free', 'ACTIVE')",
        workspace_id,
        f"w-{workspace_id.hex[:8]}",
    )
    _sql(
        name,
        "INSERT INTO users(id, display_name, locale, timezone, status) "
        "VALUES ($1, 'u', 'es-AR', 'UTC', 'ACTIVE')",
        user_id,
    )
    return workspace_id, user_id


_INSERT = (
    "INSERT INTO workspace_invitations(id, workspace_id, email, role, token_hash, "
    "invited_by_user_id, expires_at, revoked_at) "
    "VALUES (gen_random_uuid(), $1, $2, 'VIEWER', $3, $4, now() + interval '1 day', $5)"
)


def test_upgrade_adds_the_table_and_downgrade_removes_it(db: tuple[str, Config]) -> None:
    name, cfg = db
    command.upgrade(cfg, PREVIOUS)
    assert "workspace_invitations" not in _tables(name)

    command.upgrade(cfg, "head")
    assert "workspace_invitations" in _tables(name)

    command.downgrade(cfg, PREVIOUS)
    assert "workspace_invitations" not in _tables(name)


def test_the_token_hash_is_unique_and_one_open_invitation_per_address(
    db: tuple[str, Config],
) -> None:
    name, cfg = db
    command.upgrade(cfg, "head")
    workspace_id, user_id = _seed(name)
    _sql(name, _INSERT, workspace_id, "a@example.com", "h1", user_id, None)

    with pytest.raises(asyncpg.UniqueViolationError):  # the same token hash
        _sql(name, _INSERT, workspace_id, "b@example.com", "h1", user_id, None)
    with pytest.raises(asyncpg.UniqueViolationError):  # a second open one for the address
        _sql(name, _INSERT, workspace_id, "a@example.com", "h2", user_id, None)

    # a revoked one does not count, so the address can be invited again
    _sql(name, _INSERT, workspace_id, "c@example.com", "h3", user_id, datetime.now(UTC))
    _sql(name, _INSERT, workspace_id, "c@example.com", "h4", user_id, None)


def test_the_role_is_checked(db: tuple[str, Config]) -> None:
    name, cfg = db
    command.upgrade(cfg, "head")
    workspace_id, user_id = _seed(name)

    with pytest.raises(asyncpg.CheckViolationError):
        _sql(
            name,
            "INSERT INTO workspace_invitations(id, workspace_id, email, role, token_hash, "
            "invited_by_user_id, expires_at) VALUES (gen_random_uuid(), $1, 'a@example.com', "
            "'KING', 'h', $2, now())",
            workspace_id,
            user_id,
        )
