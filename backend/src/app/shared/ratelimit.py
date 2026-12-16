"""Fixed-window rate limits stored in Postgres (``rate_limits``)."""

import math
from datetime import UTC, datetime

from sqlalchemy import DateTime, String, bindparam, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.contracts import Contract
from app.shared.database import Base


class RateLimit(Base):
    """Attempt counter for one key. The window restarts on the first attempt after it ends."""

    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(primary_key=True)
    count: Mapped[int]
    window_started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RateDecision(Contract):
    allowed: bool
    retry_after_seconds: int  # time left in the window; 0 when allowed


# One statement, so concurrent attempts serialize on the row lock and none is lost.
# In DO UPDATE every expression reads the old row (``rate_limits``), under that lock.
_RESTARTED = (
    "CAST(:now AS timestamptz) - rate_limits.window_started_at "
    ">= make_interval(secs => CAST(:window_s AS double precision))"
)
_HIT = text(
    f"""
INSERT INTO rate_limits (key, count, window_started_at, updated_at)
VALUES (:key, 1, CAST(:now AS timestamptz), CAST(:now AS timestamptz))
ON CONFLICT (key) DO UPDATE SET
    count = CASE WHEN {_RESTARTED} THEN 1 ELSE rate_limits.count + 1 END,
    window_started_at = CASE WHEN {_RESTARTED}
        THEN CAST(:now AS timestamptz) ELSE rate_limits.window_started_at END,
    updated_at = CAST(:now AS timestamptz)
RETURNING count, window_started_at
"""  # noqa: S608  (only constant fragments are interpolated; values are bound)
).bindparams(bindparam("key", type_=String), bindparam("now", type_=DateTime(timezone=True)))


async def hit(
    session: AsyncSession,
    key: str,
    *,
    limit: int,
    window_seconds: int,
    now: datetime | None = None,
) -> RateDecision:
    """Count one attempt on ``key``; allowed while the count in the window is at most ``limit``.

    Does not commit: the caller decides, so a rolled-back request does not keep counting.
    """
    moment = now or datetime.now(UTC)
    count, started = (
        await session.execute(_HIT, {"key": key, "now": moment, "window_s": window_seconds})
    ).one()
    if count <= limit:
        return RateDecision(allowed=True, retry_after_seconds=0)
    left = window_seconds - (moment - started).total_seconds()
    return RateDecision(allowed=False, retry_after_seconds=max(1, math.ceil(left)))
