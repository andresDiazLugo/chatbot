"""Identity business logic."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.contract import CreateUser, UserInfo, UserStatus, normalize_email
from app.modules.identity.models import User


def _to_info(user: User) -> UserInfo:
    return UserInfo(
        id=user.id, display_name=user.display_name, email=user.email, status=user.status
    )


async def create_user(session: AsyncSession, data: CreateUser) -> UserInfo:
    user = User(
        display_name=data.display_name,
        email=normalize_email(data.email) if data.email is not None else None,
        locale=data.locale,
        timezone=data.timezone,
        status=UserStatus.ACTIVE,
    )
    session.add(user)
    await session.flush()
    return _to_info(user)


async def list_users(session: AsyncSession, user_ids: Collection[UUID]) -> list[UserInfo]:
    if not user_ids:
        return []
    users = await session.scalars(select(User).where(User.id.in_(user_ids)))
    return [_to_info(user) for user in users]


async def get_user_by_email(session: AsyncSession, email: str) -> UserInfo | None:
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    return _to_info(user) if user else None


async def get_verified_email(session: AsyncSession, user_id: UUID) -> str | None:
    user = await session.get(User, user_id)
    if user is None or user.email is None or user.email_verified_at is None:
        return None
    return normalize_email(user.email)


async def get_user(session: AsyncSession, user_id: UUID) -> UserInfo | None:
    user = await session.get(User, user_id)
    return _to_info(user) if user else None
