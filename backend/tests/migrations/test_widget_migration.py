"""Integration tests for the web widget tables migration."""

import asyncio
import uuid
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
from alembic import command
from alembic.config import Config

from app.config import get_settings

pytestmark = pytest.mark.integration
PREVIOUS = "d83227d38a8f"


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


def _columns(name: str, table: str) -> set[str]:
    rows = _sql(
        name,
        "SELECT column_name FROM information_schema.columns WHERE table_name = $1",
        table,
    )
    return {row["column_name"] for row in rows}


def _tables(name: str) -> set[str]:
    rows = _sql(
        name, "SELECT table_name FROM information_schema.tables WHERE table_schema='public'"
    )
    return {row["table_name"] for row in rows}


def _seed_channel(name: str) -> uuid.UUID:
    """A workspace, a chatbot and a channel; returns the channel id."""
    workspace_id, chatbot_id, channel_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    _sql(
        name,
        "INSERT INTO workspaces(id, name, slug, type, timezone, locale, currency, plan_key, "
        "status) VALUES ($1, 'w', $2, 'BUSINESS', 'UTC', 'es-AR', 'ARS', 'free', 'ACTIVE')",
        workspace_id,
        f"w-{workspace_id.hex[:8]}",
    )
    _sql(
        name,
        "INSERT INTO chatbots(id, workspace_id, name, status) VALUES ($1, $2, 'b', 'DRAFT')",
        chatbot_id,
        workspace_id,
    )
    _sql(
        name,
        "INSERT INTO chatbot_channels(id, workspace_id, chatbot_id, type, external_account_id, "
        "settings, status, allowed_origins, public_key) "
        "VALUES ($1, $2, $3, 'WEB_WIDGET', 'pk_a', '{}', 'ACTIVE', '[]', 'pk_a')",
        channel_id,
        workspace_id,
        chatbot_id,
    )
    return channel_id


def test_upgrade_adds_tables_and_columns(db: tuple[str, Config]) -> None:
    name, cfg = db
    command.upgrade(cfg, PREVIOUS)
    assert "widget_page_rules" not in _tables(name)

    command.upgrade(cfg, "head")

    assert {"public_key", "allowed_origins"} <= _columns(name, "chatbot_channels")
    assert {"widget_page_rules", "rate_limits"} <= _tables(name)


def test_public_key_is_unique_and_rules_cascade(db: tuple[str, Config]) -> None:
    name, cfg = db
    command.upgrade(cfg, "head")
    channel_id = _seed_channel(name)

    with pytest.raises(asyncpg.UniqueViolationError):
        _sql(
            name,
            "INSERT INTO chatbot_channels(id, workspace_id, chatbot_id, type, "
            "external_account_id, settings, status, allowed_origins, public_key) "
            "SELECT gen_random_uuid(), workspace_id, chatbot_id, 'WEB_WIDGET', 'pk_b', '{}', "
            "'ACTIVE', '[]', 'pk_a' FROM chatbot_channels WHERE id = $1",
            channel_id,
        )

    _sql(
        name,
        "INSERT INTO widget_page_rules(id, workspace_id, channel_id, position, name, "
        "url_pattern, enabled, triggers, suggested_questions, context, context_source) "
        "SELECT gen_random_uuid(), workspace_id, id, 0, 'r', '/x', true, '[]', '[]', '', "
        "'MANUAL' FROM chatbot_channels WHERE id = $1",
        channel_id,
    )
    _sql(name, "DELETE FROM chatbot_channels WHERE id = $1", channel_id)
    assert _sql(name, "SELECT 1 FROM widget_page_rules") == []


def test_downgrade_removes_and_upgrade_returns(db: tuple[str, Config]) -> None:
    name, cfg = db
    command.upgrade(cfg, "head")
    command.downgrade(cfg, PREVIOUS)
    assert "widget_page_rules" not in _tables(name)
    assert "rate_limits" not in _tables(name)
    assert "public_key" not in _columns(name, "chatbot_channels")

    command.upgrade(cfg, "head")
    assert "widget_page_rules" in _tables(name)
