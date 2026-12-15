"""Database engine, session handling, and the declarative base for all models.

Every module defines its tables with ``Base`` and receives a session through the
``get_session`` dependency. The engine connects lazily, on first use.
"""

from collections.abc import AsyncIterator
from datetime import datetime
from enum import StrEnum
from functools import lru_cache
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum, ForeignKey, MetaData, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from app.config import get_settings

# Predictable constraint names, so Alembic migrations stay stable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base shared by every module's models.

    Every ``datetime`` column is timezone-aware and every ``dict`` column is JSONB.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {  # noqa: RUF012  (SQLAlchemy reads this class attribute)
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
    }


class WorkspaceOwnedModel(Base):
    """Base for tenant-owned tables: every row has an ``id`` and a ``workspace_id``."""

    __abstract__ = True

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)

    @declared_attr
    def workspace_id(cls) -> Mapped[UUID]:  # noqa: N805  (SQLAlchemy passes the class)
        return mapped_column(ForeignKey("workspaces.id", ondelete="RESTRICT"), index=True)


def str_enum[E: StrEnum](enum_class: type[E], length: int = 32) -> Enum:
    """Column type for a ``StrEnum``: text plus a CHECK constraint with the allowed values."""
    return Enum(
        enum_class,
        native_enum=False,
        create_constraint=True,
        length=length,
        name=enum_class.__name__.lower(),
        values_callable=lambda members: [member.value for member in members],
    )


def created_at_column() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(str(get_settings().database_url), pool_pre_ping=True)


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, rolled back if the request fails."""
    async with get_session_factory()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
