"""Public contract of the identity module: create and read users.

The functions delegate to ``service``. It is imported inside each function because
``service`` itself uses the types defined here (a top-level import would be circular).
"""

from enum import StrEnum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.contracts import Contract


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class CreateUser(Contract):
    display_name: str
    email: str | None = None
    locale: str
    timezone: str


class UserInfo(Contract):
    id: UUID
    display_name: str
    email: str | None
    status: UserStatus


async def create_user(session: AsyncSession, data: CreateUser) -> UserInfo:
    from app.modules.identity import service

    return await service.create_user(session, data)


async def get_user(session: AsyncSession, user_id: UUID) -> UserInfo | None:
    from app.modules.identity import service

    return await service.get_user(session, user_id)
