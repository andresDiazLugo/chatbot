"""Public contract of the identity module: create and read users.

The functions delegate to ``service``. It is imported inside each function because
``service`` itself uses the types defined here (a top-level import would be circular).
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from pydantic import Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.shared.contracts import Contract
from app.shared.database import get_session
from app.shared.errors import AppError
from app.shared.mail import EmailMessage, Mailer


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


_EMAIL = re.compile(r"[^@\s<>,;\"]+@[^@\s<>,;\".]+(\.[^@\s<>,;\".]+)+")
MAX_EMAIL_LENGTH = 254
MAX_USER_AGENT_LENGTH = 255


def is_storable_text(value: str) -> bool:
    """Whether Postgres text can hold ``value``: no NUL byte and valid UTF-8 (no surrogates)."""
    if "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def is_valid_email(email: str) -> bool:
    """Whether ``email`` (already normalized) is safe to use as a mail recipient."""
    return (
        len(email) <= MAX_EMAIL_LENGTH
        and is_storable_text(email)
        and _EMAIL.fullmatch(email) is not None
    )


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


async def list_users(session: AsyncSession, user_ids: Collection[UUID]) -> list[UserInfo]:
    """The users with these ids (unknown ids are skipped), for modules that show people."""
    from app.modules.identity import service

    return await service.list_users(session, user_ids)


async def get_user_by_email(session: AsyncSession, email: str) -> UserInfo | None:
    """The user registered with this email (any case), if there is one."""
    from app.modules.identity import service

    return await service.get_user_by_email(session, email)


async def get_verified_email(session: AsyncSession, user_id: UUID) -> str | None:
    """The user's email if they have verified it, else ``None``."""
    from app.modules.identity import service

    return await service.get_verified_email(session, user_id)


async def get_user(session: AsyncSession, user_id: UUID) -> UserInfo | None:
    from app.modules.identity import service

    return await service.get_user(session, user_id)


class RequestMeta(Contract):
    """Where a request came from. The IP is canonicalized by the flows, not here."""

    ip_address: str | None = None
    user_agent: str | None = None

    @field_validator("user_agent")
    @classmethod
    def _truncate(cls, value: str | None) -> str | None:
        return value[:MAX_USER_AGENT_LENGTH] if value is not None else None


class Register(Contract):
    email: str
    password: str = Field(repr=False)
    display_name: str = Field(min_length=1, max_length=100)
    locale: str = "es-AR"
    timezone: str = "America/Argentina/Buenos_Aires"

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        if not is_valid_email(normalize_email(value)):
            raise ValueError("Not a valid email address")
        return value


class LoginResult(Contract):
    user: UserInfo
    session_id: UUID
    session_token: str = Field(repr=False)  # shown once, to the client that logged in
    expires_at: datetime


class AuthenticatedUser(Contract):
    user_id: UUID
    session_id: UUID


class SessionInfo(Contract):
    id: UUID
    client: SessionClient
    user_agent: str | None
    ip_address: str | None
    created_at: datetime
    last_seen_at: datetime
    current: bool


class InvalidCredentialsError(AppError):
    code = "invalid_credentials"


class EmailNotVerifiedError(AppError):
    code = "email_not_verified"


class TooManyAttemptsError(AppError):
    code = "too_many_attempts"

    def __init__(self, message: str, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class InvalidOrExpiredTokenError(AppError):
    code = "invalid_or_expired_token"


class SessionNotFoundError(AppError):
    code = "session_not_found"


class UserNotFoundError(AppError):
    code = "user_not_found"


class NotAuthenticatedError(AppError):
    code = "not_authenticated"


class OriginNotAllowedError(AppError):
    code = "origin_not_allowed"


@dataclass(frozen=True, repr=False)
class PendingEmail:
    """An email that a use case decided to send but has not sent.

    The caller sends it after it has answered the client (``deliver_email``), so the
    response time never depends on the mail server. ``repr`` hides the message: it holds
    a one-time token.
    """

    message: EmailMessage
    user_id: UUID | None
    kind: str

    def __repr__(self) -> str:
        return f"PendingEmail(kind={self.kind!r})"


async def register(
    session: AsyncSession,
    data: Register,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> PendingEmail | None:
    from app.modules.identity import auth

    return await auth.register(session, data, meta, settings, now=now)


async def deliver_email(
    session: AsyncSession, mailer: Mailer, pending: PendingEmail, meta: RequestMeta | None
) -> None:
    """Send a pending email. A failure is logged and recorded, never raised."""
    from app.modules.identity import auth

    await auth.deliver_email(session, mailer, pending, meta)


async def verify_email(session: AsyncSession, token: str, *, now: datetime | None = None) -> None:
    from app.modules.identity import auth

    await auth.verify_email(session, token, now=now)


async def login(
    session: AsyncSession,
    mailer: Mailer,
    email: str,
    password: str,
    client: SessionClient,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> LoginResult:
    from app.modules.identity import auth

    return await auth.login(session, mailer, email, password, client, meta, settings, now=now)


async def authenticate(
    session: AsyncSession, token: str, settings: Settings, *, now: datetime | None = None
) -> AuthenticatedUser | None:
    from app.modules.identity import auth

    return await auth.authenticate(session, token, settings, now=now)


async def logout(
    session: AsyncSession,
    auth_user: AuthenticatedUser,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> None:
    from app.modules.identity import auth

    await auth.logout(session, auth_user, meta, now=now)


async def list_sessions(
    session: AsyncSession, auth_user: AuthenticatedUser, *, now: datetime | None = None
) -> list[SessionInfo]:
    from app.modules.identity import auth

    return await auth.list_sessions(session, auth_user, now=now)


async def revoke_session(
    session: AsyncSession,
    auth_user: AuthenticatedUser,
    session_id: UUID,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> None:
    from app.modules.identity import auth

    await auth.revoke_session(session, auth_user, session_id, meta, now=now)


async def revoke_other_sessions(
    session: AsyncSession,
    auth_user: AuthenticatedUser,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> int:
    from app.modules.identity import auth

    return await auth.revoke_other_sessions(session, auth_user, meta, now=now)


async def suspend_user(
    session: AsyncSession, user_id: UUID, *, now: datetime | None = None
) -> None:
    from app.modules.identity import auth

    await auth.suspend_user(session, user_id, now=now)


async def forgot_password(
    session: AsyncSession,
    email: str,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> PendingEmail | None:
    from app.modules.identity import auth

    return await auth.forgot_password(session, email, meta, settings, now=now)


async def set_password_as_admin(
    session: AsyncSession, email: str, new_password: str, *, now: datetime | None = None
) -> None:
    """Set a user's password from the command line, without a reset token.

    Marks the email verified and revokes every session. Whoever calls it has database access.
    """
    from app.modules.identity import auth

    await auth.set_password_as_admin(session, email, new_password, now=now)


async def reset_password(
    session: AsyncSession,
    token: str,
    new_password: str,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> None:
    from app.modules.identity import auth

    await auth.reset_password(session, token, new_password, meta, now=now)


async def change_password(
    session: AsyncSession,
    auth_user: AuthenticatedUser,
    current_password: str,
    new_password: str,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> None:
    from app.modules.identity import auth

    await auth.change_password(
        session, auth_user, current_password, new_password, meta, settings, now=now
    )


async def current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedUser:
    # Imported here: ``http`` imports this module.
    from app.modules.identity import http

    return await http.require_user(request, session, settings)


# The only thing other modules' routers need to require a logged-in user.
CurrentUser = Annotated[AuthenticatedUser, Depends(current_user)]
