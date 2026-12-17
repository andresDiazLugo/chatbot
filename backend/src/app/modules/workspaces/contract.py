"""Public contract of the workspaces module.

Other modules use this file to read workspaces and check membership. The functions
delegate to ``service``; it is imported inside each function because ``service``
itself uses the types defined here (a top-level import would be circular).
"""

from enum import StrEnum
from typing import Self
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.contracts import Contract
from app.shared.errors import AppError


class WorkspaceStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    ARCHIVED = "ARCHIVED"


class WorkspaceRole(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    ADVISOR = "ADVISOR"
    TESTER = "TESTER"
    VIEWER = "VIEWER"


class MemberStatus(StrEnum):
    INVITED = "INVITED"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    REMOVED = "REMOVED"


class SlugAlreadyTakenError(AppError):
    code = "workspace_slug_taken"


class WorkspaceNotFoundError(AppError):
    code = "workspace_not_found"


class ForbiddenError(AppError):
    code = "forbidden"


class MemberNotFoundError(AppError):
    code = "member_not_found"


class CreateWorkspace(Contract):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
    type: str = Field(default="BUSINESS", min_length=1, max_length=40)
    timezone: str
    locale: str = Field(min_length=2, max_length=16)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    plan_key: str = "free"
    owner_display_name: str = Field(min_length=1, max_length=120)
    owner_email: str | None = None

    @field_validator("timezone")
    @classmethod
    def timezone_must_exist(cls, value: str) -> str:
        if value not in available_timezones():
            raise ValueError(f"Unknown timezone: {value}")
        return value


class CreateWorkspaceRequest(Contract):
    """What a signed-in user chooses when creating a workspace; they become its owner."""

    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
    timezone: str
    locale: str = Field(min_length=2, max_length=16)
    currency: str = Field(pattern=r"^[A-Z]{3}$")

    @field_validator("timezone")
    @classmethod
    def timezone_must_exist(cls, value: str) -> str:
        if value not in available_timezones():
            raise ValueError("Unknown timezone")
        return value


class UpdateWorkspace(Contract):
    """What can change in a workspace; the slug, currency and plan stay fixed."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = None
    locale: str | None = Field(default=None, min_length=2, max_length=16)

    @field_validator("timezone")
    @classmethod
    def timezone_must_exist(cls, value: str | None) -> str | None:
        if value is not None and value not in available_timezones():
            raise ValueError("Unknown timezone")
        return value

    @model_validator(mode="after")
    def something_changes(self) -> Self:
        if self.name is None and self.timezone is None and self.locale is None:
            raise ValueError("Nothing to change")
        return self


class WorkspaceInfo(Contract):
    id: UUID
    name: str
    slug: str
    timezone: str
    locale: str
    currency: str
    plan_key: str
    status: WorkspaceStatus


class MembershipInfo(Contract):
    workspace_id: UUID
    user_id: UUID
    role: WorkspaceRole
    status: MemberStatus


class WorkspaceSummary(Contract):
    """A workspace the user belongs to, with their role in it."""

    workspace: WorkspaceInfo
    role: WorkspaceRole


class MemberInfo(Contract):
    user_id: UUID
    display_name: str
    email: str | None
    role: WorkspaceRole
    status: MemberStatus


class ChangeRole(Contract):
    role: WorkspaceRole


class CreatedWorkspace(Contract):
    workspace: WorkspaceInfo
    owner_user_id: UUID


async def create_workspace_with_owner(
    session: AsyncSession, data: CreateWorkspace
) -> CreatedWorkspace:
    from app.modules.workspaces import service

    return await service.create_workspace_with_owner(session, data)


async def get_workspace(session: AsyncSession, workspace_id: UUID) -> WorkspaceInfo | None:
    from app.modules.workspaces import service

    return await service.get_workspace(session, workspace_id)


async def get_membership(
    session: AsyncSession, workspace_id: UUID, user_id: UUID
) -> MembershipInfo | None:
    from app.modules.workspaces import service

    return await service.get_membership(session, workspace_id, user_id)


async def enable_microapp(session: AsyncSession, workspace_id: UUID, microapp_key: str) -> None:
    """Enable a micro-app for the workspace (idempotent). Callers validate the key."""
    from app.modules.workspaces import service

    await service.enable_microapp(session, workspace_id, microapp_key)


async def list_enabled_microapps(session: AsyncSession, workspace_id: UUID) -> frozenset[str]:
    from app.modules.workspaces import service

    return await service.list_enabled_microapps(session, workspace_id)


async def create_workspace_for(
    session: AsyncSession, user_id: UUID, data: CreateWorkspaceRequest
) -> WorkspaceInfo:
    """Create a workspace owned by an existing user. Raises ``SlugAlreadyTakenError``."""
    from app.modules.workspaces import service

    return await service.create_workspace_for(session, user_id, data)


async def list_my_workspaces(session: AsyncSession, user_id: UUID) -> list[WorkspaceSummary]:
    from app.modules.workspaces import service

    return await service.list_my_workspaces(session, user_id)


async def update_workspace(
    session: AsyncSession, workspace_id: UUID, data: UpdateWorkspace
) -> WorkspaceInfo:
    from app.modules.workspaces import service

    return await service.update_workspace(session, workspace_id, data)


async def list_members(session: AsyncSession, workspace_id: UUID) -> list[MemberInfo]:
    """The workspace's members that were not removed, with their name and email."""
    from app.modules.workspaces import service

    return await service.list_members(session, workspace_id)


async def change_role(
    session: AsyncSession,
    workspace_id: UUID,
    actor: MembershipInfo,
    user_id: UUID,
    role: WorkspaceRole,
) -> MemberInfo:
    """Raises ``MemberNotFoundError`` or ``ForbiddenError`` (see ``policy``)."""
    from app.modules.workspaces import service

    return await service.change_role(session, workspace_id, actor, user_id, role)


async def remove_member(
    session: AsyncSession, workspace_id: UUID, actor: MembershipInfo, user_id: UUID
) -> None:
    """Remove a member, or let ``actor`` leave. Raises ``MemberNotFoundError`` or
    ``ForbiddenError``."""
    from app.modules.workspaces import service

    await service.remove_member(session, workspace_id, actor, user_id)
