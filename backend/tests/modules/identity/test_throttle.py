import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import Settings, get_settings
from app.modules.identity.throttle import (
    ThrottlePolicy,
    ThrottleScope,
    blocked_until,
    clear,
    policies,
    record_failure,
    throttle_key,
)

pytestmark = pytest.mark.integration

T0 = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


def _policy(scope: ThrottleScope) -> ThrottlePolicy:
    return policies(get_settings())[scope]


def _key(scope: ThrottleScope) -> str:
    return throttle_key(scope, f"{uuid4()}@mail.com" if scope.endswith("-account") else "10.0.0.1")


async def test_account_blocks_after_5_failures_for_1_minute(db_session: AsyncSession) -> None:
    key, policy = _key("login-account"), _policy("login-account")
    for i in range(4):
        assert await record_failure(db_session, key, policy, T0 + i * MINUTE / 60) is None
    now = T0 + 4 * MINUTE / 60
    assert await blocked_until(db_session, key, now) is None

    assert await record_failure(db_session, key, policy, now) == now + MINUTE

    assert await blocked_until(db_session, key, now) == now + MINUTE
    assert await blocked_until(db_session, key, now + MINUTE) is None


async def test_account_block_doubles_and_caps_at_1_hour(db_session: AsyncSession) -> None:
    key, policy = _key("login-account"), _policy("login-account")
    now = T0
    blocks: list[timedelta] = []
    for failure in range(1, 13):
        until = await record_failure(db_session, key, policy, now)
        if failure < 5:
            assert until is None
        else:
            assert until is not None
            blocks.append(until - now)
        now += timedelta(seconds=1)
    expected = [1, 2, 4, 8, 16, 32, 60, 60]
    assert blocks == [timedelta(minutes=m) for m in expected]


async def test_account_counter_resets_after_24h_quiet(db_session: AsyncSession) -> None:
    key, policy = _key("login-account"), _policy("login-account")
    for _ in range(4):
        await record_failure(db_session, key, policy, T0)

    later = T0 + timedelta(hours=24, seconds=1)
    assert await record_failure(db_session, key, policy, later) is None  # counts as failure 1
    for _ in range(3):
        assert await record_failure(db_session, key, policy, later) is None
    assert await record_failure(db_session, key, policy, later) == later + MINUTE  # failure 5


async def test_account_counter_resets_only_24h_after_the_last_failure(
    db_session: AsyncSession,
) -> None:
    key, policy = _key("login-account"), _policy("login-account")
    await record_failure(db_session, key, policy, T0)
    near_end = T0 + timedelta(hours=23)
    for _ in range(3):
        assert await record_failure(db_session, key, policy, near_end) is None

    fifth = T0 + timedelta(hours=24, seconds=1)  # 24h after the first, 1h after the last
    assert await record_failure(db_session, key, policy, fifth) == fifth + MINUTE


async def test_account_quiet_period_edge_is_inclusive(db_session: AsyncSession) -> None:
    key, policy = _key("login-account"), _policy("login-account")
    for _ in range(4):
        await record_failure(db_session, key, policy, T0)

    exactly = T0 + timedelta(hours=24)  # not yet "more than 24h": same counter
    assert await record_failure(db_session, key, policy, exactly) == exactly + MINUTE


async def test_account_expired_block_keeps_the_count_and_the_next_failure_doubles(
    db_session: AsyncSession,
) -> None:
    key, policy = _key("login-account"), _policy("login-account")
    for _ in range(5):
        await record_failure(db_session, key, policy, T0)  # blocked until T0 + 1m

    later = T0 + 10 * MINUTE  # the block has expired
    assert await blocked_until(db_session, key, later) is None
    assert await record_failure(db_session, key, policy, later) == later + 2 * MINUTE


@pytest.mark.parametrize(
    ("scope", "setting"),
    [
        ("login-account", "auth_login_account_max_failures"),
        ("login-ip", "auth_login_ip_max_failures"),
        ("forgot-account", "auth_forgot_account_per_hour"),
    ],
)
async def test_first_failure_blocks_when_the_maximum_is_1(
    db_session: AsyncSession, scope: ThrottleScope, setting: str
) -> None:
    settings = Settings(database_url="postgresql+asyncpg://u:p@localhost/db", **{setting: 1})  # type: ignore[arg-type]
    policy = policies(settings)[scope]
    key = _key(scope)

    until = await record_failure(db_session, key, policy, T0)

    assert until is not None
    assert until > T0
    assert await blocked_until(db_session, key, T0) == until


async def test_ip_block_does_not_double(db_session: AsyncSession) -> None:
    key, policy = _key("login-ip"), _policy("login-ip")
    for _ in range(30):
        await record_failure(db_session, key, policy, T0)
    later = T0 + timedelta(minutes=1)
    assert await record_failure(db_session, key, policy, later) == later + timedelta(minutes=15)
    again = T0 + timedelta(minutes=2)
    assert await record_failure(db_session, key, policy, again) == again + timedelta(minutes=15)


async def test_ip_blocks_at_30_failures_in_15_minutes_not_31_in_16(
    db_session: AsyncSession,
) -> None:
    policy = _policy("login-ip")
    key = _key("login-ip")
    for _ in range(29):
        assert await record_failure(db_session, key, policy, T0) is None
    now = T0 + timedelta(minutes=15)  # exactly at the window edge: still the same window
    assert await record_failure(db_session, key, policy, now) == now + timedelta(minutes=15)

    # 31 failures spread evenly over 16 minutes: the window (fixed, from the first
    # failure) restarts after 15 minutes, so the count never reaches 30.
    slow = throttle_key("login-ip", "10.0.0.2")
    step = timedelta(minutes=16) / 30
    for i in range(31):
        assert await record_failure(db_session, slow, policy, T0 + i * step) is None
    assert await blocked_until(db_session, slow, T0 + timedelta(minutes=16)) is None


async def test_clear_removes_the_block(db_session: AsyncSession) -> None:
    key, policy = _key("login-account"), _policy("login-account")
    for _ in range(5):
        await record_failure(db_session, key, policy, T0)
    assert await blocked_until(db_session, key, T0) is not None

    await clear(db_session, key)

    assert await blocked_until(db_session, key, T0) is None
    assert await record_failure(db_session, key, policy, T0) is None  # counter starts over


async def test_concurrent_failures_are_both_counted() -> None:
    engine = create_async_engine(str(get_settings().database_url))
    key, policy = _key("login-account"), _policy("login-account")

    async def fail() -> None:
        async with AsyncSession(engine) as session:
            await record_failure(session, key, policy, T0)
            await session.commit()

    try:
        await asyncio.gather(fail(), fail())
        async with AsyncSession(engine) as session:
            failures = (
                await session.execute(
                    text("SELECT failures FROM auth_throttles WHERE key = :key"), {"key": key}
                )
            ).scalar_one()
        assert failures == 2
    finally:
        async with AsyncSession(engine) as session:
            await clear(session, key)
            await session.commit()
        await engine.dispose()


@pytest.mark.parametrize(
    ("scope", "limit"), [("register-ip", 10), ("forgot-ip", 10), ("forgot-account", 3)]
)
async def test_per_hour_limits_block_for_the_rest_of_the_hour(
    db_session: AsyncSession, scope: ThrottleScope, limit: int
) -> None:
    key, policy = _key(scope), _policy(scope)
    start = T0  # window starts at the first failure
    for _ in range(limit - 1):
        assert await record_failure(db_session, key, policy, start + 10 * MINUTE) is None
    # the first failure above set the window start at start + 10m; hour ends at start + 70m
    now = start + 30 * MINUTE
    assert await record_failure(db_session, key, policy, now) == start + 70 * MINUTE
    assert await blocked_until(db_session, key, start + 69 * MINUTE) == start + 70 * MINUTE
    assert await blocked_until(db_session, key, start + 70 * MINUTE) is None


async def test_twenty_concurrent_failures_each_see_a_distinct_count() -> None:
    engine = create_async_engine(str(get_settings().database_url), poolclass=NullPool)
    key, policy = _key("login-account"), _policy("login-account")

    async def fail() -> datetime | None:
        async with AsyncSession(engine) as session:
            until = await record_failure(session, key, policy, T0)
            await session.commit()
            return until

    try:
        results = await asyncio.gather(*(fail() for _ in range(20)))
        minutes = Counter(None if r is None else (r - T0) // MINUTE for r in results)
        assert minutes == Counter([None] * 4 + [1, 2, 4, 8, 16, 32] + [60] * 10)
    finally:
        async with AsyncSession(engine) as session:
            await clear(session, key)
            await session.commit()
        await engine.dispose()
