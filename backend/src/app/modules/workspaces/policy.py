"""Who may do what in a workspace: the one place the role rules live.

Roles, from most to least powerful: ``OWNER``, ``ADMIN``, and then ``ADVISOR``, ``TESTER`` and
``VIEWER``. The owner never changes (ownership does not move), so a workspace always has one.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.contract import AuthenticatedUser
from app.modules.workspaces import contract
from app.modules.workspaces.contract import (
    ForbiddenError,
    MembershipInfo,
    MemberStatus,
    WorkspaceNotFoundError,
    WorkspaceRole,
)

WRITE_ROLES = frozenset({WorkspaceRole.OWNER, WorkspaceRole.ADMIN})
ASSIGNABLE = frozenset(
    {WorkspaceRole.ADMIN, WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER}
)
_MANAGEABLE: dict[WorkspaceRole, frozenset[WorkspaceRole]] = {
    WorkspaceRole.OWNER: ASSIGNABLE,
    WorkspaceRole.ADMIN: frozenset(
        {WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER}
    ),
}


def can_manage(actor: WorkspaceRole, target: WorkspaceRole) -> bool:
    """Whether ``actor`` may change the role of, or remove, a member who has ``target``."""
    return target in _MANAGEABLE.get(actor, frozenset())


def can_grant(actor: WorkspaceRole, role: WorkspaceRole) -> bool:
    """Whether ``actor`` may give ``role`` (to a new member or by changing a role)."""
    return role in _MANAGEABLE.get(actor, frozenset())


async def require_member(
    session: AsyncSession, user: AuthenticatedUser, workspace_id: UUID, *, write: bool
) -> MembershipInfo:
    """The caller's membership. Raises ``WorkspaceNotFoundError`` for anyone who is not an
    active member, and ``ForbiddenError`` for a member who may read but not write."""
    membership = await contract.get_membership(session, workspace_id, user.user_id)
    if membership is None or membership.status is not MemberStatus.ACTIVE:
        raise WorkspaceNotFoundError("Workspace not found")
    if write and membership.role not in WRITE_ROLES:
        raise ForbiddenError("Your role cannot change this")
    return membership
