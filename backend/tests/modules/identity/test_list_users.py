"""``list_users``: the people other modules show, found by id."""

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity import contract as identity

pytestmark = pytest.mark.integration


async def make(session: AsyncSession, name: str) -> identity.UserInfo:
    return await identity.create_user(
        session,
        identity.CreateUser(
            display_name=name,
            email=f"{uuid4().hex[:8]}@example.com",
            locale="en-US",
            timezone="UTC",
        ),
    )


async def test_it_returns_the_users_asked_for_and_skips_unknown_ids(
    db_session: AsyncSession,
) -> None:
    first, second = await make(db_session, "First"), await make(db_session, "Second")
    await make(db_session, "Not asked for")

    found = await identity.list_users(db_session, [first.id, second.id, uuid4()])

    assert {user.display_name for user in found} == {"First", "Second"}


async def test_no_ids_means_no_users_and_no_query(db_session: AsyncSession) -> None:
    assert await identity.list_users(db_session, []) == []
