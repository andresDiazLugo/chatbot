import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plans import contract
from app.modules.plans.contract import PlanLimitExceededError, check_within_limit


def test_count_below_the_limit_is_allowed() -> None:
    check_within_limit(limit_key="chatbots", limit=3, current_count=2)


def test_count_at_the_limit_is_rejected() -> None:
    with pytest.raises(PlanLimitExceededError) as error:
        check_within_limit(limit_key="chatbots", limit=3, current_count=3)

    assert error.value.limit_key == "chatbots"
    assert error.value.limit == 3


@pytest.mark.integration
async def test_free_plan_limits_are_seeded(db_session: AsyncSession) -> None:
    assert await contract.get_limit(db_session, "free", "chatbots") == 3
    assert await contract.get_limit(db_session, "free", "channels") == 3


@pytest.mark.integration
async def test_unknown_limit_returns_none(db_session: AsyncSession) -> None:
    assert await contract.get_limit(db_session, "free", "unknown") is None
