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


class SessionClient(StrEnum):
    WEB = "WEB"
    MOBILE = "MOBILE"


class OneTimeTokenPurpose(StrEnum):
    VERIFY_EMAIL = "VERIFY_EMAIL"
    RESET_PASSWORD = "RESET_PASSWORD"  # noqa: S105


class AuthEventType(StrEnum):
    REGISTERED = "REGISTERED"
    EMAIL_VERIFIED = "EMAIL_VERIFIED"
    LOGIN_SUCCEEDED = "LOGIN_SUCCEEDED"
    LOGIN_FAILED = "LOGIN_FAILED"
    LOGIN_THROTTLED = "LOGIN_THROTTLED"
    LOGGED_OUT = "LOGGED_OUT"
    SESSION_REVOKED = "SESSION_REVOKED"
    PASSWORD_CHANGED = "PASSWORD_CHANGED"  # noqa: S105
    PASSWORD_RESET_REQUESTED = "PASSWORD_RESET_REQUESTED"  # noqa: S105
    PASSWORD_RESET = "PASSWORD_RESET"  # noqa: S105
    EMAIL_SEND_FAILED = "EMAIL_SEND_FAILED"


def normalize_email(email: str) -> str:
    """The stored form of an email: trimmed and lowercased."""
    return email.strip().lower()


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
