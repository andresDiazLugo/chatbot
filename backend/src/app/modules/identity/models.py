"""Tables owned by the identity module."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.orm import Mapped, mapped_column

from app.modules.identity.contract import UserStatus
from app.shared.database import Base, created_at_column, str_enum


class User(Base):
    """Someone who uses the product. Platform-wide: not owned by a workspace."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    display_name: Mapped[str]
    email: Mapped[str | None] = mapped_column(unique=True)
    locale: Mapped[str]
    timezone: Mapped[str]
    status: Mapped[UserStatus] = mapped_column(str_enum(UserStatus))
    created_at: Mapped[datetime] = created_at_column()
