"""Workspaces business logic."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity import contract as identity
from app.modules.workspaces.contract import (
    CreatedWorkspace,
    CreateWorkspace,
    MembershipInfo,
    MemberStatus,
    SlugAlreadyTakenError,
    WorkspaceInfo,
    WorkspaceRole,
    WorkspaceStatus,
)
from app.modules.workspaces.models import Workspace, WorkspaceMember, WorkspaceMicroapp


def _to_info(workspace: Workspace) -> WorkspaceInfo:
    return WorkspaceInfo(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        timezone=workspace.timezone,
        locale=workspace.locale,
        currency=workspace.currency,
        plan_key=workspace.plan_key,
        status=workspace.status,
    )


async def create_workspace_with_owner(
    session: AsyncSession, data: CreateWorkspace
) -> CreatedWorkspace:
    """Create the workspace, its owner user, and the owner's membership together."""
    existing = await session.scalar(select(Workspace.id).where(Workspace.slug == data.slug))
    if existing is not None:
        raise SlugAlreadyTakenError(f"Slug already in use: {data.slug}")

    owner = await identity.create_user(
        session,
        identity.CreateUser(
            display_name=data.owner_display_name,
            email=data.owner_email,
            locale=data.locale,
            timezone=data.timezone,
        ),
    )
    workspace = Workspace(
        name=data.name,
        slug=data.slug,
        type=data.type,
        timezone=data.timezone,
        locale=data.locale,
        currency=data.currency,
        plan_key=data.plan_key,
        status=WorkspaceStatus.ACTIVE,
    )
    session.add(workspace)
    await session.flush()

    session.add(
        WorkspaceMember(
            workspace_id=workspace.id,
            user_id=owner.id,
            role=WorkspaceRole.OWNER,
            status=MemberStatus.ACTIVE,
            joined_at=datetime.now(UTC),
        )
    )
    await session.flush()
    return CreatedWorkspace(workspace=_to_info(workspace), owner_user_id=owner.id)


async def get_workspace(session: AsyncSession, workspace_id: UUID) -> WorkspaceInfo | None:
    workspace = await session.get(Workspace, workspace_id)
    return _to_info(workspace) if workspace else None


async def get_membership(
    session: AsyncSession, workspace_id: UUID, user_id: UUID
) -> MembershipInfo | None:
    member = await session.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    if member is None:
        return None
    return MembershipInfo(
        workspace_id=member.workspace_id,
        user_id=member.user_id,
        role=member.role,
        status=member.status,
    )


async def enable_microapp(session: AsyncSession, workspace_id: UUID, microapp_key: str) -> None:
    statement = insert(WorkspaceMicroapp).values(
        workspace_id=workspace_id,
        microapp_key=microapp_key,
        enabled=True,
        settings={},
        enabled_at=datetime.now(UTC),
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[WorkspaceMicroapp.workspace_id, WorkspaceMicroapp.microapp_key],
            set_={"enabled": True, "enabled_at": statement.excluded.enabled_at},
        )
    )


async def list_enabled_microapps(session: AsyncSession, workspace_id: UUID) -> frozenset[str]:
    keys = await session.scalars(
        select(WorkspaceMicroapp.microapp_key).where(
            WorkspaceMicroapp.workspace_id == workspace_id, WorkspaceMicroapp.enabled.is_(True)
        )
    )
    return frozenset(keys)
