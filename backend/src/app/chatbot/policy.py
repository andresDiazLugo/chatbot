"""Who may read and change a workspace's chatbot settings: web channels and page knowledge.

Checked in the use case path (the admin router calls it first), never by looking at roles
in route code. A person who is not an active member learns nothing: the workspace does not
exist for them.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.contract import AuthenticatedUser
from app.modules.workspaces import contract as workspaces
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole
from app.shared.errors import AppError

WRITE_ROLES = frozenset({WorkspaceRole.OWNER, WorkspaceRole.ADMIN})


class WorkspaceNotFoundError(AppError):
    code = "workspace_not_found"


class ForbiddenError(AppError):
    code = "forbidden"


async def require_member(
    session: AsyncSession, auth_user: AuthenticatedUser, workspace_id: UUID, *, write: bool
) -> None:
    """Raises ``WorkspaceNotFoundError`` for anyone who is not an active member, and
    ``ForbiddenError`` for a member who may read but not write."""
    membership = await workspaces.get_membership(session, workspace_id, auth_user.user_id)
    if membership is None or membership.status is not MemberStatus.ACTIVE:
        raise WorkspaceNotFoundError("Workspace not found")
    if write and membership.role not in WRITE_ROLES:
        raise ForbiddenError("Your role cannot change this")
