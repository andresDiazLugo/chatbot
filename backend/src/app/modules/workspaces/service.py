"""Workspaces business logic."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity import contract as identity
from app.modules.workspaces import policy
from app.modules.workspaces.contract import (
    CreatedWorkspace,
    CreateWorkspace,
    CreateWorkspaceRequest,
    ForbiddenError,
    MemberInfo,
    MemberNotFoundError,
    MembershipInfo,
    MemberStatus,
    SlugAlreadyTakenError,
    UpdateWorkspace,
    WorkspaceInfo,
    WorkspaceNotFoundError,
    WorkspaceRole,
    WorkspaceStatus,
    WorkspaceSummary,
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


async def create_workspace_for(
    session: AsyncSession, user_id: UUID, data: CreateWorkspaceRequest
) -> WorkspaceInfo:
    if await session.scalar(select(Workspace.id).where(Workspace.slug == data.slug)) is not None:
        raise SlugAlreadyTakenError(f"Slug already in use: {data.slug}")
    workspace = Workspace(
        name=data.name,
        slug=data.slug,
        type="BUSINESS",
        timezone=data.timezone,
        locale=data.locale,
        currency=data.currency,
        plan_key="free",
        status=WorkspaceStatus.ACTIVE,
    )
    session.add(workspace)
    await session.flush()
    session.add(
        WorkspaceMember(
            workspace_id=workspace.id,
            user_id=user_id,
            role=WorkspaceRole.OWNER,
            status=MemberStatus.ACTIVE,
            joined_at=datetime.now(UTC),
        )
    )
    await session.flush()
    return _to_info(workspace)


async def list_my_workspaces(session: AsyncSession, user_id: UUID) -> list[WorkspaceSummary]:
    rows = await session.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(
            WorkspaceMember.user_id == user_id,
            WorkspaceMember.status == MemberStatus.ACTIVE,
            Workspace.status == WorkspaceStatus.ACTIVE,
        )
        .order_by(Workspace.name, Workspace.id)
    )
    return [WorkspaceSummary(workspace=_to_info(w), role=role) for w, role in rows]


async def update_workspace(
    session: AsyncSession, workspace_id: UUID, data: UpdateWorkspace
) -> WorkspaceInfo:
    workspace = await session.get(Workspace, workspace_id)
    if workspace is None:
        raise WorkspaceNotFoundError("Workspace not found")
    if data.name is not None:
        workspace.name = data.name
    if data.timezone is not None:
        workspace.timezone = data.timezone
    if data.locale is not None:
        workspace.locale = data.locale
    await session.flush()
    return _to_info(workspace)


async def _member_row(session: AsyncSession, workspace_id: UUID, user_id: UUID) -> WorkspaceMember:
    member = await session.scalar(
        select(WorkspaceMember)
        .where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
            WorkspaceMember.status != MemberStatus.REMOVED,
        )
        .with_for_update()
    )
    if member is None:
        raise MemberNotFoundError("Member not found")
    return member


async def _member_info(session: AsyncSession, member: WorkspaceMember) -> MemberInfo:
    [user] = await identity.list_users(session, [member.user_id])
    return MemberInfo(
        user_id=member.user_id,
        display_name=user.display_name,
        email=user.email,
        role=member.role,
        status=member.status,
    )


async def list_members(session: AsyncSession, workspace_id: UUID) -> list[MemberInfo]:
    members = list(
        await session.scalars(
            select(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.status != MemberStatus.REMOVED,
            )
            .order_by(WorkspaceMember.role, WorkspaceMember.user_id)
        )
    )
    users = {u.id: u for u in await identity.list_users(session, [m.user_id for m in members])}
    return [
        MemberInfo(
            user_id=m.user_id,
            display_name=users[m.user_id].display_name,
            email=users[m.user_id].email,
            role=m.role,
            status=m.status,
        )
        for m in members
    ]


async def change_role(
    session: AsyncSession,
    workspace_id: UUID,
    actor: MembershipInfo,
    user_id: UUID,
    role: WorkspaceRole,
) -> MemberInfo:
    target = await _member_row(session, workspace_id, user_id)
    # The policy also covers changing your own role: an admin cannot manage an admin and
    # nobody manages the owner.
    if not policy.can_manage(actor.role, target.role) or not policy.can_grant(actor.role, role):
        raise ForbiddenError("Your role cannot make this change")
    target.role = role
    await session.flush()
    return await _member_info(session, target)


async def remove_member(
    session: AsyncSession, workspace_id: UUID, actor: MembershipInfo, user_id: UUID
) -> None:
    target = await _member_row(session, workspace_id, user_id)
    leaving = target.user_id == actor.user_id
    allowed = (
        target.role is not WorkspaceRole.OWNER
        if leaving
        else policy.can_manage(actor.role, target.role)
    )
    if not allowed:
        raise ForbiddenError("Your role cannot remove this member")
    target.status = MemberStatus.REMOVED
    await session.flush()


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
    await set_microapp_enabled(session, workspace_id, microapp_key, enabled=True)


async def set_microapp_enabled(
    session: AsyncSession, workspace_id: UUID, microapp_key: str, *, enabled: bool
) -> None:
    statement = insert(WorkspaceMicroapp).values(
        workspace_id=workspace_id,
        microapp_key=microapp_key,
        enabled=enabled,
        settings={},
        enabled_at=datetime.now(UTC),
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[WorkspaceMicroapp.workspace_id, WorkspaceMicroapp.microapp_key],
            set_={"enabled": enabled, "enabled_at": statement.excluded.enabled_at},
        )
    )


async def list_enabled_microapps(session: AsyncSession, workspace_id: UUID) -> frozenset[str]:
    keys = await session.scalars(
        select(WorkspaceMicroapp.microapp_key).where(
            WorkspaceMicroapp.workspace_id == workspace_id, WorkspaceMicroapp.enabled.is_(True)
        )
    )
    return frozenset(keys)
