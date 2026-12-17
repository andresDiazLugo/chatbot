"""The workspaces and members API: who may read and write, and what it returns."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.workspaces import contract as workspaces
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole
from app.modules.workspaces.models import WorkspaceMember
from tests.modules.workspaces.conftest import Actor, make_setup, member, new_user

pytestmark = pytest.mark.integration

NEW = {
    "name": "Barber Shop",
    "slug": "barber-shop-api",
    "timezone": "America/Argentina/Buenos_Aires",
    "locale": "es-AR",
    "currency": "ARS",
}
OWNER, ADMIN = WorkspaceRole.OWNER, WorkspaceRole.ADMIN
ADVISOR, TESTER, VIEWER = WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER


async def role_of(session: AsyncSession, workspace_id: Any, user_id: Any) -> Any:
    info = await workspaces.get_membership(session, workspace_id, user_id)
    return None if info is None else (info.role, info.status)


# ------------------------------------------------------------------------ create and list


async def test_creating_a_workspace_makes_the_caller_its_owner(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    actor.user = await new_user(db_session)

    response = await client.post("/workspaces", json=NEW)

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["slug"], body["plan_key"], body["status"]) == ("barber-shop-api", "free", "ACTIVE")
    assert await role_of(db_session, body["id"], actor.user.user_id) == (OWNER, MemberStatus.ACTIVE)
    assert actor.commits == 1


async def test_a_taken_slug_is_a_409(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    await make_setup(db_session, "taken-slug-api")
    actor.user = await new_user(db_session)

    response = await client.post("/workspaces", json={**NEW, "slug": "taken-slug-api"})

    assert (response.status_code, response.json()["error"]["code"]) == (409, "workspace_slug_taken")


@pytest.mark.parametrize(
    "change", [{"slug": "Not Valid"}, {"timezone": "Mars/Base"}, {"currency": "peso"}, {"name": ""}]
)
async def test_an_invalid_workspace_is_a_422_that_hides_the_input(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, change: dict[str, str]
) -> None:
    actor.user = await new_user(db_session)

    response = await client.post("/workspaces", json={**NEW, **change})

    assert response.status_code == 422
    echoed = next(iter(change.values()))
    assert not echoed or echoed not in response.text
    assert actor.commits == 0


async def test_the_list_has_only_my_active_workspaces_with_my_role(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    mine = await make_setup(db_session, "list-mine-api")
    shared = await make_setup(db_session, "list-shared-api")
    left = await make_setup(db_session, "list-left-api")
    await make_setup(db_session, "list-other-api")
    user = mine.owner
    for setup, role, status in (
        (shared, VIEWER, MemberStatus.ACTIVE),
        (left, ADMIN, MemberStatus.REMOVED),
    ):
        db_session.add(
            WorkspaceMember(
                workspace_id=setup.workspace_id, user_id=user.user_id, role=role, status=status
            )
        )
    await db_session.flush()
    actor.user = user

    response = await client.get("/workspaces")

    assert response.status_code == 200
    listed = {item["workspace"]["slug"]: item["role"] for item in response.json()}
    assert listed == {"list-mine-api": "OWNER", "list-shared-api": "VIEWER"}
    assert actor.commits == 0


async def test_unauthenticated_is_401_everywhere(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "anon-api")
    responses = [
        await client.get("/workspaces"),
        await client.post("/workspaces", json=NEW),
        await client.get(setup.url),
        await client.patch(setup.url, json={"name": "X"}),
        await client.get(f"{setup.url}/members"),
        await client.delete(f"{setup.url}/members/{setup.owner.user_id}"),
    ]
    assert [r.status_code for r in responses] == [401] * 6


# ------------------------------------------------------------------------ read and rename


@pytest.mark.parametrize("role", list(WorkspaceRole))
async def test_every_active_member_can_read(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"read-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    one = await client.get(setup.url)
    members = await client.get(f"{setup.url}/members")

    assert (one.status_code, members.status_code) == (200, 200)
    assert one.json()["id"] == str(setup.workspace_id)
    assert {m["role"] for m in members.json()} >= {"OWNER", role.value}


@pytest.mark.parametrize("role", [OWNER, ADMIN])
async def test_owner_and_admin_can_rename(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"rename-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    response = await client.patch(
        setup.url, json={"name": "New name", "timezone": "UTC", "locale": "en-US"}
    )

    assert response.status_code == 200, response.text
    assert (response.json()["name"], response.json()["timezone"]) == ("New name", "UTC")
    assert response.json()["slug"] == f"rename-{role.value.lower()}-api"  # never changes
    assert actor.commits == 1


@pytest.mark.parametrize("role", [ADVISOR, TESTER, VIEWER])
async def test_the_other_roles_cannot_rename(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"norename-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    response = await client.patch(setup.url, json={"name": "Hacked"})

    assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")
    info = await workspaces.get_workspace(db_session, setup.workspace_id)
    assert info is not None
    assert info.name != "Hacked"


@pytest.mark.parametrize("body", [{}, {"timezone": "Mars/Base"}, {"name": ""}])
async def test_a_rename_needs_a_valid_change(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, body: dict[str, str]
) -> None:
    setup = await make_setup(db_session, "badrename-api")
    actor.user = setup.owner

    response = await client.patch(setup.url, json=body)

    assert response.status_code == 422
    assert actor.commits == 0


async def test_a_workspace_body_over_the_limit_is_a_413(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "bigbody-api")
    actor.user = setup.owner

    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"name": "' + b"x" * 40_000
        yield b"x" * 40_000 + b'"}'

    response = await client.patch(
        setup.url, content=chunks(), headers={"content-type": "application/json"}
    )

    assert (response.status_code, response.json()["error"]["code"]) == (413, "body_too_large")


# ------------------------------------------------------------------------ isolation


@pytest.mark.parametrize(
    "status", [None, MemberStatus.INVITED, MemberStatus.SUSPENDED, MemberStatus.REMOVED]
)
async def test_someone_who_is_not_an_active_member_gets_404_everywhere(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, status: MemberStatus | None
) -> None:
    setup = await make_setup(db_session, f"outsider-{status.value.lower() if status else 'none'}")
    if status is None:
        actor.user = await new_user(db_session)
    else:
        actor.user = await member(db_session, setup.workspace_id, ADMIN, status)
    target = setup.owner.user_id

    responses = [
        await client.get(setup.url),
        await client.patch(setup.url, json={"name": "X"}),
        await client.get(f"{setup.url}/members"),
        await client.patch(f"{setup.url}/members/{target}", json={"role": "VIEWER"}),
        await client.delete(f"{setup.url}/members/{target}"),
    ]
    assert [r.status_code for r in responses] == [404] * 5
    assert {r.json()["error"]["code"] for r in responses} == {"workspace_not_found"}
    assert await role_of(db_session, setup.workspace_id, target) == (OWNER, MemberStatus.ACTIVE)


async def test_a_user_of_another_workspace_is_not_a_member_here(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    mine = await make_setup(db_session, "iso-a-api")
    theirs = await make_setup(db_session, "iso-b-api")
    actor.user = mine.owner

    changed = await client.patch(
        f"{mine.url}/members/{theirs.owner.user_id}", json={"role": "VIEWER"}
    )
    removed = await client.delete(f"{mine.url}/members/{theirs.owner.user_id}")

    assert (changed.status_code, removed.status_code) == (404, 404)
    assert changed.json()["error"]["code"] == "member_not_found"
    assert await role_of(db_session, theirs.workspace_id, theirs.owner.user_id) == (
        OWNER,
        MemberStatus.ACTIVE,
    )


# ------------------------------------------------------------------------ members


async def test_the_member_list_shows_who_they_are(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "members-list-api")
    viewer = await member(db_session, setup.workspace_id, VIEWER)
    await member(db_session, setup.workspace_id, TESTER, MemberStatus.REMOVED)
    actor.user = setup.owner

    response = await client.get(f"{setup.url}/members")

    listed = {m["user_id"]: m for m in response.json()}
    assert set(listed) == {str(setup.owner.user_id), str(viewer.user_id)}  # not the removed one
    assert listed[str(viewer.user_id)]["role"] == "VIEWER"
    assert listed[str(viewer.user_id)]["display_name"] == "Viewer"
    assert "@example.com" in listed[str(viewer.user_id)]["email"]


ROLE_CHANGES = [
    # (actor, target, new role, allowed)
    (OWNER, VIEWER, ADMIN, True),
    (OWNER, ADMIN, TESTER, True),
    (OWNER, ADVISOR, VIEWER, True),
    (ADMIN, VIEWER, TESTER, True),
    (ADMIN, ADVISOR, VIEWER, True),
    (ADMIN, ADMIN, VIEWER, False),
    (ADMIN, VIEWER, ADMIN, False),
    (ADMIN, OWNER, ADMIN, False),
    (OWNER, VIEWER, OWNER, False),
    (ADVISOR, VIEWER, TESTER, False),
    (TESTER, VIEWER, ADVISOR, False),
    (VIEWER, ADVISOR, VIEWER, False),
]


@pytest.mark.parametrize(("actor_role", "target_role", "new_role", "allowed"), ROLE_CHANGES)
async def test_changing_a_role_follows_the_policy(
    client: AsyncClient,
    actor: Actor,
    db_session: AsyncSession,
    actor_role: WorkspaceRole,
    target_role: WorkspaceRole,
    new_role: WorkspaceRole,
    allowed: bool,
) -> None:
    slug = f"role-{actor_role.value}-{target_role.value}-{new_role.value}".lower()
    setup = await make_setup(db_session, slug)
    if actor_role is OWNER:
        actor.user = setup.owner
    else:
        actor.user = await member(db_session, setup.workspace_id, actor_role)
    if target_role is OWNER:
        target_id = setup.owner.user_id
    else:
        target_id = (await member(db_session, setup.workspace_id, target_role)).user_id

    response = await client.patch(f"{setup.url}/members/{target_id}", json={"role": new_role.value})

    expected = (new_role if allowed else target_role, MemberStatus.ACTIVE)
    assert await role_of(db_session, setup.workspace_id, target_id) == expected
    if allowed:
        assert response.status_code == 200, response.text
        assert response.json()["role"] == new_role.value
        assert actor.commits == 1
    else:
        assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")
        assert actor.commits == 0


@pytest.mark.parametrize("role", [OWNER, ADMIN])
async def test_nobody_changes_their_own_role(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"selfrole-{role.value.lower()}-api")
    actor.user = (
        setup.owner if role is OWNER else await member(db_session, setup.workspace_id, role)
    )

    response = await client.patch(
        f"{setup.url}/members/{actor.user.user_id}", json={"role": "VIEWER"}
    )

    assert response.status_code == 403
    assert await role_of(db_session, setup.workspace_id, actor.user.user_id) == (
        role,
        MemberStatus.ACTIVE,
    )


async def test_a_read_only_member_is_refused_before_the_body_is_read(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "authz-first-api")
    actor.user = await member(db_session, setup.workspace_id, VIEWER)

    response = await client.patch(
        f"{setup.url}/members/{setup.owner.user_id}", json={"role": "KING"}
    )

    assert response.status_code == 403


async def test_an_unknown_role_is_a_422(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "badrole-api")
    viewer = await member(db_session, setup.workspace_id, VIEWER)
    actor.user = setup.owner

    response = await client.patch(f"{setup.url}/members/{viewer.user_id}", json={"role": "KING"})

    assert response.status_code == 422


REMOVALS = [
    (OWNER, ADMIN, True),
    (OWNER, VIEWER, True),
    (ADMIN, VIEWER, True),
    (ADMIN, ADMIN, False),
    (ADMIN, OWNER, False),
    (ADVISOR, VIEWER, False),
    (VIEWER, ADVISOR, False),
]


@pytest.mark.parametrize(("actor_role", "target_role", "allowed"), REMOVALS)
async def test_removing_a_member_follows_the_policy(
    client: AsyncClient,
    actor: Actor,
    db_session: AsyncSession,
    actor_role: WorkspaceRole,
    target_role: WorkspaceRole,
    allowed: bool,
) -> None:
    setup = await make_setup(db_session, f"remove-{actor_role.value}-{target_role.value}".lower())
    actor.user = (
        setup.owner
        if actor_role is OWNER
        else await member(db_session, setup.workspace_id, actor_role)
    )
    target_id = (
        setup.owner.user_id
        if target_role is OWNER
        else (await member(db_session, setup.workspace_id, target_role)).user_id
    )

    response = await client.delete(f"{setup.url}/members/{target_id}")

    after = await role_of(db_session, setup.workspace_id, target_id)
    if allowed:
        assert response.status_code == 204
        assert after[1] is MemberStatus.REMOVED
        assert actor.commits == 1
    else:
        assert response.status_code == 403
        assert after == (target_role, MemberStatus.ACTIVE)
        assert actor.commits == 0


@pytest.mark.parametrize("role", [ADMIN, ADVISOR, TESTER, VIEWER])
async def test_a_member_can_leave_and_then_loses_access(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"leave-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    left = await client.delete(f"{setup.url}/members/{actor.user.user_id}")
    after = await client.get(setup.url)

    assert left.status_code == 204
    assert after.status_code == 404
    again = await client.delete(f"{setup.url}/members/{actor.user.user_id}")
    assert again.status_code == 404


async def test_the_owner_cannot_leave(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "ownerleave-api")
    actor.user = setup.owner

    response = await client.delete(f"{setup.url}/members/{setup.owner.user_id}")

    assert response.status_code == 403
    assert await role_of(db_session, setup.workspace_id, setup.owner.user_id) == (
        OWNER,
        MemberStatus.ACTIVE,
    )


async def test_removing_someone_already_removed_is_a_404(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "removed-twice-api")
    gone = await member(db_session, setup.workspace_id, VIEWER, MemberStatus.REMOVED)
    actor.user = setup.owner

    response = await client.delete(f"{setup.url}/members/{gone.user_id}")

    assert (response.status_code, response.json()["error"]["code"]) == (404, "member_not_found")
