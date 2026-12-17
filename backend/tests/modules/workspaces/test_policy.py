"""Who may manage whom: one table, checked for every pair of roles."""

import pytest

from app.modules.workspaces import policy
from app.modules.workspaces.contract import WorkspaceRole

OWNER, ADMIN = WorkspaceRole.OWNER, WorkspaceRole.ADMIN
LOWER = {WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER}

MANAGES: dict[WorkspaceRole, set[WorkspaceRole]] = {
    OWNER: {ADMIN, *LOWER},
    ADMIN: set(LOWER),
    **{role: set() for role in LOWER},
}


@pytest.mark.parametrize("actor", list(WorkspaceRole))
@pytest.mark.parametrize("target", list(WorkspaceRole))
def test_who_may_manage_whom(actor: WorkspaceRole, target: WorkspaceRole) -> None:
    assert policy.can_manage(actor, target) is (target in MANAGES[actor])


@pytest.mark.parametrize("actor", list(WorkspaceRole))
@pytest.mark.parametrize("role", list(WorkspaceRole))
def test_who_may_grant_which_role(actor: WorkspaceRole, role: WorkspaceRole) -> None:
    assert policy.can_grant(actor, role) is (role in MANAGES[actor])


def test_the_owner_role_is_never_assignable_and_nobody_manages_the_owner() -> None:
    assert OWNER not in policy.ASSIGNABLE
    assert not any(policy.can_manage(actor, OWNER) for actor in WorkspaceRole)
    assert not any(policy.can_grant(actor, OWNER) for actor in WorkspaceRole)


def test_only_owner_and_admin_write_to_the_workspace() -> None:
    assert {OWNER, ADMIN} == policy.WRITE_ROLES
