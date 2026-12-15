"""Tables owned by the workspaces module."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.workspaces.contract import MemberStatus, WorkspaceRole, WorkspaceStatus
from app.shared.database import Base, WorkspaceOwnedModel, created_at_column, str_enum


class Workspace(Base):
    """The tenant. Every tenant-owned row points here through ``workspace_id``."""

    __tablename__ = "workspaces"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str]
    slug: Mapped[str] = mapped_column(unique=True)
    type: Mapped[str]
    timezone: Mapped[str]
    locale: Mapped[str]
    currency: Mapped[str]
    plan_key: Mapped[str]
    status: Mapped[WorkspaceStatus] = mapped_column(str_enum(WorkspaceStatus))
    created_at: Mapped[datetime] = created_at_column()


class WorkspaceMember(WorkspaceOwnedModel):
    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    role: Mapped[WorkspaceRole] = mapped_column(str_enum(WorkspaceRole))
    status: Mapped[MemberStatus] = mapped_column(str_enum(MemberStatus))
    invited_by_user_id: Mapped[UUID | None]
    joined_at: Mapped[datetime | None]


class WorkspaceMicroapp(Base):
    """Which micro-apps a workspace has enabled, with their settings."""

    __tablename__ = "workspace_microapps"

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT"), primary_key=True
    )
    microapp_key: Mapped[str] = mapped_column(primary_key=True)
    enabled: Mapped[bool]
    settings: Mapped[dict[str, Any]]
    enabled_at: Mapped[datetime | None]
