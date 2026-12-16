"""Brute-force throttles: failure counters per key, stored in ``auth_throttles``.

A key is a scope plus a value (``login-ip:<ip>``). For ``-account`` scopes the value is
hashed from the normalized email, so the table never holds an address.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import Boolean, DateTime, Float, Integer, String, bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.identity.contract import normalize_email

ThrottleScope = Literal["login-account", "login-ip", "register-ip", "forgot-ip", "forgot-account"]

_HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class ThrottlePolicy:
    """How one scope counts failures and blocks.

    The count restarts when ``now - window_started_at > window`` (a fixed window from the
    first failure) or, with ``sliding``, when ``now - updated_at > window``, that is, after
    ``window`` without failures (``updated_at`` is the last failure).
    """

    max_failures: int
    window: timedelta
    block: timedelta  # length of the block once max_failures is reached
    doubling: bool  # block * 2 ** (failures - max_failures), capped at max_block
    max_block: timedelta
    sliding: bool = False  # window counts from the last failure instead of the first
    until_window_end: bool = False  # block until window_started_at + window (the per-hour limits)

    def __post_init__(self) -> None:
        if self.max_failures < 1:
            raise ValueError("max_failures must be at least 1")
        if self.window <= timedelta(0):
            raise ValueError("window must be positive")
        if self.until_window_end:
            if self.block != timedelta(0):
                raise ValueError("until_window_end has no block length: block must be zero")
            if self.doubling or self.sliding:
                raise ValueError("until_window_end cannot be combined with doubling or sliding")
            return
        if self.block <= timedelta(0):
            raise ValueError("block must be positive unless until_window_end is set")
        if self.max_block < self.block:
            raise ValueError("max_block must be at least block")


def policies(settings: Settings) -> dict[ThrottleScope, ThrottlePolicy]:
    def per_hour(limit: int) -> ThrottlePolicy:
        return ThrottlePolicy(limit, _HOUR, timedelta(0), False, _HOUR, until_window_end=True)

    ip_window = timedelta(seconds=settings.auth_login_ip_window_seconds)
    ip_block = timedelta(seconds=settings.auth_login_ip_block_seconds)
    return {
        "login-account": ThrottlePolicy(
            settings.auth_login_account_max_failures,
            timedelta(hours=24),
            timedelta(seconds=settings.auth_login_account_block_seconds),
            True,
            timedelta(seconds=settings.auth_login_account_max_block_seconds),
            sliding=True,
        ),
        "login-ip": ThrottlePolicy(
            settings.auth_login_ip_max_failures, ip_window, ip_block, False, ip_block
        ),
        "register-ip": per_hour(settings.auth_register_ip_per_hour),
        "forgot-ip": per_hour(settings.auth_forgot_ip_per_hour),
        "forgot-account": per_hour(settings.auth_forgot_account_per_hour),
    }


def throttle_key(scope: ThrottleScope, value: str) -> str:
    """``scope:value``. For ``-account`` scopes ``value`` is an email, hashed after normalizing."""
    if scope.endswith("-account"):
        value = hashlib.sha256(normalize_email(value).encode()).hexdigest()
    return f"{scope}:{value}"


async def blocked_until(session: AsyncSession, key: str, now: datetime) -> datetime | None:
    result = await session.execute(
        text(
            "SELECT blocked_until FROM auth_throttles WHERE key = :key AND blocked_until > :now"
        ).bindparams(
            bindparam("key", type_=String), bindparam("now", type_=DateTime(timezone=True))
        ),
        {"key": key, "now": now},
    )
    return result.scalar_one_or_none()


_NOW = "CAST(:now AS timestamptz)"
_WINDOW = "make_interval(secs => CAST(:window_s AS double precision))"
_BLOCK = "CAST(:block_s AS double precision)"
_MAX_BLOCK = "CAST(:max_block_s AS double precision)"
_MAX_FAILURES = "CAST(:max_failures AS integer)"


def _blocked_until_sql(failures: str, started: str) -> str:
    """SQL for the new ``blocked_until`` given SQL for the new failure count and window start."""
    return f"""CASE
        WHEN {failures} < {_MAX_FAILURES} THEN NULL
        WHEN CAST(:doubling AS boolean) THEN {_NOW} + make_interval(
            secs => least(
                {_BLOCK} * power(2, least({failures} - {_MAX_FAILURES}, 30)), {_MAX_BLOCK}
            ))
        WHEN CAST(:until_window_end AS boolean) THEN {started} + {_WINDOW}
        ELSE {_NOW} + make_interval(secs => {_BLOCK})
    END"""


# One statement, so concurrent failures serialize on the row lock and none is lost.
# In DO UPDATE every expression reads the old row (``auth_throttles``), under that lock.
_RESTARTED = f"""{_NOW} - CASE WHEN CAST(:sliding AS boolean)
    THEN auth_throttles.updated_at ELSE auth_throttles.window_started_at END > {_WINDOW}"""
_NEW_FAILURES = f"CASE WHEN {_RESTARTED} THEN 1 ELSE auth_throttles.failures + 1 END"
_NEW_STARTED = f"CASE WHEN {_RESTARTED} THEN {_NOW} ELSE auth_throttles.window_started_at END"

# Only constant fragments are interpolated; every value is a bound parameter.
RECORD_FAILURE_SQL = f"""
INSERT INTO auth_throttles (key, failures, window_started_at, blocked_until, updated_at)
VALUES (:key, 1, {_NOW}, {_blocked_until_sql("1", _NOW)}, {_NOW})
ON CONFLICT (key) DO UPDATE SET
    failures = {_NEW_FAILURES},
    window_started_at = {_NEW_STARTED},
    blocked_until = {_blocked_until_sql(f"({_NEW_FAILURES})", f"({_NEW_STARTED})")},
    updated_at = {_NOW}
RETURNING blocked_until, failures
"""  # noqa: S608

_RECORD_FAILURE = text(RECORD_FAILURE_SQL).bindparams(
    bindparam("key", type_=String),
    bindparam("now", type_=DateTime(timezone=True)),
    bindparam("max_failures", type_=Integer),
    bindparam("window_s", type_=Float),
    bindparam("block_s", type_=Float),
    bindparam("max_block_s", type_=Float),
    bindparam("doubling", type_=Boolean),
    bindparam("sliding", type_=Boolean),
    bindparam("until_window_end", type_=Boolean),
)


async def _record(
    session: AsyncSession, key: str, policy: ThrottlePolicy, now: datetime
) -> tuple[datetime | None, int]:
    result = await session.execute(
        _RECORD_FAILURE,
        {
            "key": key,
            "now": now,
            "max_failures": policy.max_failures,
            "window_s": policy.window.total_seconds(),
            "block_s": policy.block.total_seconds(),
            "max_block_s": policy.max_block.total_seconds(),
            "doubling": policy.doubling,
            "sliding": policy.sliding,
            "until_window_end": policy.until_window_end,
        },
    )
    blocked, failures = result.one()
    return blocked, failures


async def record_failure(
    session: AsyncSession, key: str, policy: ThrottlePolicy, now: datetime
) -> datetime | None:
    """Count one failure and return the new ``blocked_until``, if any. Does not commit."""
    blocked, _ = await _record(session, key, policy, now)
    return blocked


async def record_attempt(
    session: AsyncSession, key: str, policy: ThrottlePolicy, now: datetime
) -> int:
    """Count one attempt and return the new count in the current window. Does not commit.

    The count comes from the same atomic statement as ``record_failure``, so of N parallel
    attempts exactly one sees each of 1..N; a caller that acts only when the count is
    ``<= policy.max_failures`` lets exactly ``max_failures`` through, however they interleave.
    """
    _, failures = await _record(session, key, policy, now)
    return failures


async def clear(session: AsyncSession, key: str) -> None:
    await session.execute(text("DELETE FROM auth_throttles WHERE key = :key"), {"key": key})
