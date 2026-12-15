"""Tables owned by the identity module."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.identity.contract import (
    AuthEventType,
    OneTimeTokenPurpose,
    SessionClient,
    UserStatus,
)
from app.shared.database import Base, created_at_column, str_enum


class User(Base):
    """Someone who uses the product. Platform-wide: not owned by a workspace."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    display_name: Mapped[str]
    email: Mapped[str | None] = mapped_column(unique=True)
    email_verified_at: Mapped[datetime | None]
    locale: Mapped[str]
    timezone: Mapped[str]
    status: Mapped[UserStatus] = mapped_column(str_enum(UserStatus))
    created_at: Mapped[datetime] = created_at_column()


class UserPassword(Base):
    """A user's password hash, apart from ``users`` so it never travels with ``UserInfo``."""

    __tablename__ = "user_passwords"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    password_hash: Mapped[str]
    changed_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuthSession(Base):
    """A revocable login session. Only the SHA-256 of its token is stored."""

    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_user_id_revoked_at", "user_id", "revoked_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    token_hash: Mapped[str] = mapped_column(unique=True)
    client: Mapped[SessionClient] = mapped_column(str_enum(SessionClient))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    ip_address: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = created_at_column()
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    revoked_reason: Mapped[str | None]


class AuthOneTimeToken(Base):
    """An email verification or password reset token. Only its SHA-256 is stored."""

    __tablename__ = "auth_one_time_tokens"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    purpose: Mapped[OneTimeTokenPurpose] = mapped_column(str_enum(OneTimeTokenPurpose))
    token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class AuthThrottle(Base):
    """Failure counter for one throttle key (scope plus IP or email hash)."""

    __tablename__ = "auth_throttles"

    key: Mapped[str] = mapped_column(primary_key=True)
    failures: Mapped[int]
    window_started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    blocked_until: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuthEvent(Base):
    """Audit trail of authentication events. ``data`` never holds secrets."""

    __tablename__ = "auth_events"
    __table_args__ = (Index("ix_auth_events_user_id_created_at", "user_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    type: Mapped[AuthEventType] = mapped_column(str_enum(AuthEventType))
    ip_address: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(String(255))
    data: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = created_at_column()
