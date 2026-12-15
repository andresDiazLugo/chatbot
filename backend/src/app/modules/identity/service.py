"""Identity business logic."""

from uuid import UUID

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


async def get_user(session: AsyncSession, user_id: UUID) -> UserInfo | None:
    user = await session.get(User, user_id)
    return _to_info(user) if user else None
