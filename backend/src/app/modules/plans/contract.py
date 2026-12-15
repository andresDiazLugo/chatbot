"""Public contract of the plans module: read limits and enforce them.

Usage from another module, before creating something limited:

    limit = await plans.get_limit(session, workspace.plan_key, "chatbots")
    plans.check_within_limit("chatbots", limit, current_count)
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plans.models import PlanLimit
from app.shared.errors import AppError


class PlanLimitExceededError(AppError):
    code = "plan_limit_exceeded"

    def __init__(self, limit_key: str, limit: int) -> None:
        super().__init__(f"Plan limit reached for {limit_key}: {limit}")
        self.limit_key = limit_key
        self.limit = limit


async def get_limit(session: AsyncSession, plan_key: str, limit_key: str) -> int | None:
    """Return the limit, or ``None`` when the plan does not define it."""
    row = await session.get(PlanLimit, (plan_key, limit_key))
    return row.limit_value if row else None


def check_within_limit(limit_key: str, limit: int | None, current_count: int) -> None:
    """Raise if creating one more item would exceed the limit. ``None`` means no limit."""
    if limit is not None and current_count >= limit:
        raise PlanLimitExceededError(limit_key, limit)
