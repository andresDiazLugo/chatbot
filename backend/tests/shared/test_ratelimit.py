"""Integration tests for the Postgres fixed-window rate limiter."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.shared.ratelimit import hit

pytestmark = pytest.mark.integration
T0 = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)


def _key() -> str:
    return f"test:{uuid.uuid4()}"


async def test_allows_up_to_the_limit_then_denies(db_session: AsyncSession) -> None:
    key = _key()
    results = [await hit(db_session, key, limit=3, window_seconds=60, now=T0) for _ in range(5)]
    assert [r.allowed for r in results] == [True, True, True, False, False]


async def test_denied_retry_after_is_time_left_in_window(db_session: AsyncSession) -> None:
    key = _key()
    await hit(db_session, key, limit=1, window_seconds=60, now=T0)
    denied = await hit(db_session, key, limit=1, window_seconds=60, now=T0 + timedelta(seconds=20))
    assert not denied.allowed
    assert denied.retry_after_seconds == 40


async def test_window_resets_after_window_seconds(db_session: AsyncSession) -> None:
    key = _key()
    await hit(db_session, key, limit=1, window_seconds=60, now=T0)
    assert not (await hit(db_session, key, limit=1, window_seconds=60, now=T0)).allowed
    later = await hit(db_session, key, limit=1, window_seconds=60, now=T0 + timedelta(seconds=61))
    assert later.allowed


async def test_keys_are_independent(db_session: AsyncSession) -> None:
    first, second = _key(), _key()
    await hit(db_session, first, limit=1, window_seconds=60, now=T0)
    assert (await hit(db_session, second, limit=1, window_seconds=60, now=T0)).allowed


async def test_hit_allows_exactly_limit_in_parallel() -> None:
    engine = create_async_engine(str(get_settings().database_url), poolclass=NullPool)
    key = _key()

    async def attempt() -> bool:
        async with AsyncSession(engine) as session:
            decision = await hit(session, key, limit=10, window_seconds=60, now=T0)
            await session.commit()
            return decision.allowed

    try:
        results = await asyncio.gather(*(attempt() for _ in range(12)))
        assert sum(results) == 10
    finally:
        async with AsyncSession(engine) as session:
            await session.execute(text("DELETE FROM rate_limits WHERE key = :key"), {"key": key})
            await session.commit()
        await engine.dispose()
