"""Invitations by email: the rules for inviting, revoking and accepting.

The token is random and shown only in the email; only its SHA-256 is stored. Every way an
accept can fail (unknown, used, revoked, expired, meant for another email, suspended member)
raises the same ``InvitationNotFoundError`` so nothing leaks about who was invited.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.identity import contract as identity
from app.modules.workspaces import emails, policy
from app.modules.workspaces.contract import (
    ForbiddenError,
    InvitationAlreadyExistsError,
    InvitationInfo,
    InvitationNotFoundError,
    InviteMember,
    MemberAlreadyExistsError,
    MembershipInfo,
    MemberStatus,
    TooManyInvitationsError,
    WorkspaceNotFoundError,
    WorkspaceStatus,
)
from app.modules.workspaces.models import Workspace, WorkspaceInvitation, WorkspaceMember
from app.shared.mail import Mailer

TOKEN_PREFIX = "mhi_"  # noqa: S105  (a public prefix, not a secret)
LIFETIME = timedelta(days=7)
MAX_PENDING = 50


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _info(invitation: WorkspaceInvitation) -> InvitationInfo:
    return InvitationInfo(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        invited_by_user_id=invitation.invited_by_user_id,
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
    )


def _open(workspace_id: UUID, now: datetime) -> tuple[ColumnElement[bool], ...]:
    """The filter for invitations that can still be accepted."""
    return (
        WorkspaceInvitation.workspace_id == workspace_id,
        WorkspaceInvitation.accepted_at.is_(None),
        WorkspaceInvitation.revoked_at.is_(None),
        WorkspaceInvitation.expires_at > now,
    )


async def invite_member(
    session: AsyncSession,
    mailer: Mailer,
    settings: Settings,
    workspace_id: UUID,
    actor: MembershipInfo,
    data: InviteMember,
) -> InvitationInfo:
    if not policy.can_grant(actor.role, data.role):
        raise ForbiddenError("Your role cannot invite this role")
    now = datetime.now(UTC)

    # One invite at a time per workspace: the checks below (duplicate address, the cap) and
    # the insert must not interleave with another invite to the same workspace.
    workspace = await session.scalar(
        select(Workspace).where(Workspace.id == workspace_id).with_for_update()
    )
    if workspace is None or workspace.status is not WorkspaceStatus.ACTIVE:
        raise WorkspaceNotFoundError("Workspace not found")

    user = await identity.get_user_by_email(session, data.email)
    if user is not None:
        taken = await session.scalar(
            select(WorkspaceMember.id).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user.id,
                WorkspaceMember.status != MemberStatus.REMOVED,
            )
        )
        if taken is not None:
            raise MemberAlreadyExistsError("That person is already a member")

    # An expired invitation still holds the address: settle it before checking for a live one.
    stale = await session.scalars(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.workspace_id == workspace_id,
            WorkspaceInvitation.email == data.email,
            WorkspaceInvitation.accepted_at.is_(None),
            WorkspaceInvitation.revoked_at.is_(None),
            WorkspaceInvitation.expires_at <= now,
        )
    )
    for old in stale:
        old.revoked_at = now
    await session.flush()

    if await session.scalar(
        select(WorkspaceInvitation.id).where(
            *_open(workspace_id, now), WorkspaceInvitation.email == data.email
        )
    ):
        raise InvitationAlreadyExistsError("That address already has a pending invitation")
    pending = await session.scalar(
        select(func.count()).select_from(WorkspaceInvitation).where(*_open(workspace_id, now))
    )
    if (pending or 0) >= MAX_PENDING:
        raise TooManyInvitationsError("Too many pending invitations; revoke some first")

    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    invitation = WorkspaceInvitation(
        workspace_id=workspace_id,
        email=data.email,
        role=data.role,
        token_hash=_hash(token),
        invited_by_user_id=actor.user_id,
        expires_at=now + LIFETIME,
    )
    session.add(invitation)
    await session.flush()

    inviter = await identity.get_user(session, actor.user_id)
    if inviter is None:
        raise WorkspaceNotFoundError("Workspace not found")
    link = f"{str(settings.public_web_url).rstrip('/')}/invitations#token={token}"
    # Sent before the caller commits: if the mail fails, the request rolls back with it.
    await mailer.send(
        emails.invitation_email(data.email, workspace.name, inviter.display_name, data.role, link)
    )
    return _info(invitation)


async def list_invitations(session: AsyncSession, workspace_id: UUID) -> list[InvitationInfo]:
    found = await session.scalars(
        select(WorkspaceInvitation)
        .where(*_open(workspace_id, datetime.now(UTC)))
        .order_by(WorkspaceInvitation.created_at, WorkspaceInvitation.id)
    )
    return [_info(invitation) for invitation in found]


async def revoke_invitation(
    session: AsyncSession, workspace_id: UUID, actor: MembershipInfo, invitation_id: UUID
) -> None:
    invitation = await session.scalar(
        select(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.id == invitation_id,
            *_open(workspace_id, datetime.now(UTC)),
        )
        .with_for_update()
    )
    if invitation is None:
        raise InvitationNotFoundError("Invitation not found")
    if not policy.can_manage(actor.role, invitation.role):
        raise ForbiddenError("Your role cannot revoke this invitation")
    invitation.revoked_at = datetime.now(UTC)
    await session.flush()


async def accept_invitation(session: AsyncSession, user_id: UUID, token: str) -> MembershipInfo:
    now = datetime.now(UTC)
    invitation = await session.scalar(
        select(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.token_hash == _hash(token),
            WorkspaceInvitation.accepted_at.is_(None),
            WorkspaceInvitation.revoked_at.is_(None),
            WorkspaceInvitation.expires_at > now,
        )
        .with_for_update()
    )
    if invitation is None:
        raise InvitationNotFoundError("Invitation not found")
    if await identity.get_verified_email(session, user_id) != invitation.email:
        raise InvitationNotFoundError("Invitation not found")
    workspace = await session.get(Workspace, invitation.workspace_id)
    if workspace is None or workspace.status is not WorkspaceStatus.ACTIVE:
        raise InvitationNotFoundError("Invitation not found")

    member = await session.scalar(
        select(WorkspaceMember)
        .where(
            WorkspaceMember.workspace_id == invitation.workspace_id,
            WorkspaceMember.user_id == user_id,
        )
        .with_for_update()
    )
    if member is None:
        member = WorkspaceMember(workspace_id=invitation.workspace_id, user_id=user_id)
        session.add(member)
    elif member.status is MemberStatus.SUSPENDED:
        raise InvitationNotFoundError("Invitation not found")
    if member.status is not MemberStatus.ACTIVE:
        member.role = invitation.role
        member.status = MemberStatus.ACTIVE
        member.invited_by_user_id = invitation.invited_by_user_id
        member.joined_at = now
    invitation.accepted_at = now
    await session.flush()
    return MembershipInfo(
        workspace_id=member.workspace_id,
        user_id=member.user_id,
        role=member.role,
        status=member.status,
    )
