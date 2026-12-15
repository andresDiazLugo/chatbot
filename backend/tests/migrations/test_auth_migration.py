"""Integration tests for the authentication tables migration (d83227d38a8f)."""

import asyncio
import uuid
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
from alembic import command
from alembic.config import Config

from app.config import get_settings
from app.modules.identity.contract import normalize_email

pytestmark = pytest.mark.integration
PREVIOUS = "fc5ebbcdd54b"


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


def _insert(name: str, *emails: str) -> None:
    _sql(
        name,
        "INSERT INTO users(id, display_name, email, locale, timezone, status) "
        "SELECT gen_random_uuid(), 'u', e, 'es-AR', 'UTC', 'ACTIVE' "
        "FROM unnest($1::text[]) AS e",
        list(emails),
    )


def _emails(name: str) -> list[str]:
    return sorted(r["email"] for r in _sql(name, "SELECT email FROM users"))


def test_collision_aborts_before_any_change(db: tuple[str, Config]) -> None:
    name, cfg = db
    command.upgrade(cfg, PREVIOUS)
    _insert(name, "a@x.com", "A@x.com", " Ana@Mail.com ")
    with pytest.raises(RuntimeError) as err:
        command.upgrade(cfg, "head")
    assert str(err.value) == (
        "Two users share the email a@x.com after lowercasing; resolve it by hand before migrating"
    )
    assert _emails(name) == [" Ana@Mail.com ", "A@x.com", "a@x.com"]
    version = _sql(name, "SELECT version_num FROM alembic_version")[0]
    assert version["version_num"] == PREVIOUS


def test_collision_with_surrounding_tab_aborts(db: tuple[str, Config]) -> None:
    name, cfg = db
    command.upgrade(cfg, PREVIOUS)
    _insert(name, "tab@x.com", "Tab@X.com\t")
    with pytest.raises(RuntimeError, match=r"tab@x\.com"):
        command.upgrade(cfg, "head")
    assert _emails(name) == ["Tab@X.com\t", "tab@x.com"]


def test_upgrade_matches_normalize_email_and_round_trips(
    db: tuple[str, Config],
) -> None:
    name, cfg = db
    command.upgrade(cfg, PREVIOUS)
    raw = [" Ana@Mail.com ", "Keep@Me.COM", "\tTab@X.com\n"]
    _insert(name, *raw)
    command.upgrade(cfg, "head")
    expected = sorted(normalize_email(e) for e in raw)
    assert expected == ["ana@mail.com", "keep@me.com", "tab@x.com"]
    assert _emails(name) == expected
    command.downgrade(cfg, "-1")
    command.upgrade(cfg, "head")
    assert _emails(name) == expected
