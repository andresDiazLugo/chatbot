"""Invitations by email: who may invite, what is stored, and who may accept."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity import contract as identity
from app.modules.identity.models import User
from app.modules.workspaces import contract as workspaces
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole, WorkspaceStatus
from app.modules.workspaces.models import Workspace, WorkspaceInvitation, WorkspaceMember
from app.shared.mail import get_mailer
from tests.fakes.mailer import FakeMailer
from tests.modules.workspaces.conftest import Actor, Setup, make_setup, member, new_user

pytestmark = pytest.mark.integration
OWNER, ADMIN = WorkspaceRole.OWNER, WorkspaceRole.ADMIN
ADVISOR, TESTER, VIEWER = WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER


async def invite(
    client: AsyncClient, setup: Setup, email: str = "ana@example.com", role: str = "VIEWER"
) -> Any:
    return await client.post(f"{setup.url}/invitations", json={"email": email, "role": role})


async def rows(session: AsyncSession, setup: Setup) -> list[WorkspaceInvitation]:
    found = await session.scalars(
        select(WorkspaceInvitation).where(WorkspaceInvitation.workspace_id == setup.workspace_id)
    )
    return list(found)


async def accept(client: AsyncClient, token: str) -> Any:
    return await client.post("/invitations/accept", json={"token": token})


# ------------------------------------------------------------------------ inviting


async def test_inviting_stores_only_the_hash_and_emails_a_link(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "inv-basic-api")
    actor.user = setup.owner

    response = await invite(client, setup, " Ana@Example.com ", "ADVISOR")

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["email"], body["role"]) == ("ana@example.com", "ADVISOR")
    assert "token" not in response.text and "mhi_" not in response.text
    [stored] = await rows(db_session, setup)
    token = mailer.last_token()
    assert token.startswith("mhi_")
    assert token not in stored.token_hash and stored.token_hash != token
    assert len(stored.token_hash) == 64
    assert (stored.invited_by_user_id, stored.accepted_at, stored.revoked_at) == (
        setup.owner.user_id,
        None,
        None,
    )
    assert timedelta(days=6, hours=23) < stored.expires_at - datetime.now(UTC) <= timedelta(days=7)
    [message] = mailer.sent
    assert message.to == "ana@example.com"
    assert f"http://localhost:5173/invitations#token={token}" in message.text
    assert "inv-basic-api" in message.text  # the workspace name
    assert actor.commits == 1


@pytest.mark.parametrize(
    ("actor_role", "role", "allowed"),
    [
        (OWNER, "ADMIN", True),
        (OWNER, "VIEWER", True),
        (OWNER, "OWNER", False),
        (ADMIN, "VIEWER", True),
        (ADMIN, "TESTER", True),
        (ADMIN, "ADMIN", False),
        (ADMIN, "OWNER", False),
        (ADVISOR, "VIEWER", False),
        (TESTER, "VIEWER", False),
        (VIEWER, "VIEWER", False),
    ],
)
async def test_who_may_invite_which_role(
    client: AsyncClient,
    actor: Actor,
    db_session: AsyncSession,
    mailer: FakeMailer,
    actor_role: WorkspaceRole,
    role: str,
    allowed: bool,
) -> None:
    setup = await make_setup(db_session, f"inv-who-{actor_role.value}-{role}".lower())
    actor.user = (
        setup.owner
        if actor_role is OWNER
        else await member(db_session, setup.workspace_id, actor_role)
    )

    response = await invite(client, setup, role=role)

    if allowed:
        assert response.status_code == 201, response.text
    elif role == "OWNER":
        assert response.status_code == 422  # not a role that can be invited
    else:
        assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")
    assert len(mailer.sent) == (1 if allowed else 0)
    assert len(await rows(db_session, setup)) == (1 if allowed else 0)
    assert actor.commits == (1 if allowed else 0)


async def test_non_members_get_404_on_every_invitation_route(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "inv-outsider-api")
    other = await make_setup(db_session, "inv-outsider-b-api")
    actor.user = other.owner

    created = await invite(client, setup)
    listed = await client.get(f"{setup.url}/invitations")
    revoked = await client.delete(f"{setup.url}/invitations/{uuid4()}")

    assert [r.status_code for r in (created, listed, revoked)] == [404, 404, 404]
    assert await rows(db_session, setup) == []


@pytest.mark.parametrize("email", ["", "not-an-email", "a b@example.com", "x" * 250 + "@e.com"])
async def test_an_invalid_email_is_a_422(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, email: str
) -> None:
    setup = await make_setup(db_session, "inv-bademail-api")
    actor.user = setup.owner

    response = await invite(client, setup, email)

    assert response.status_code == 422
    assert actor.commits == 0


async def test_inviting_someone_who_is_already_a_member_is_a_409(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "inv-member-api")
    existing = await new_user(db_session, email="here@example.com")
    db_session.add(
        WorkspaceMember(
            workspace_id=setup.workspace_id,
            user_id=existing.user_id,
            role=VIEWER,
            status=MemberStatus.ACTIVE,
        )
    )
    await db_session.flush()
    actor.user = setup.owner

    response = await invite(client, setup, "HERE@example.com")

    assert (response.status_code, response.json()["error"]["code"]) == (
        409,
        "member_already_exists",
    )
    assert mailer.sent == []


async def test_a_pending_invitation_blocks_a_second_one_for_the_same_address(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "inv-dup-api")
    actor.user = setup.owner
    await invite(client, setup)

    again = await invite(client, setup, "ANA@example.com")

    assert (again.status_code, again.json()["error"]["code"]) == (409, "invitation_already_exists")
    assert len(mailer.sent) == 1
    assert len(await rows(db_session, setup)) == 1


async def test_an_expired_invitation_does_not_block_a_new_one(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "inv-expired-redo-api")
    actor.user = setup.owner
    await invite(client, setup)
    [old] = await rows(db_session, setup)
    old.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.flush()

    again = await invite(client, setup)

    assert again.status_code == 201, again.text
    assert len(await rows(db_session, setup)) == 2
    old_token, new_token = mailer.sent[0].text, mailer.sent[1].text
    assert old_token != new_token


async def test_the_same_address_can_be_invited_to_two_workspaces(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    first = await make_setup(db_session, "inv-two-a-api")
    second = await make_setup(db_session, "inv-two-b-api")
    actor.user = first.owner
    assert (await invite(client, first)).status_code == 201
    actor.user = second.owner
    assert (await invite(client, second)).status_code == 201


async def test_at_most_fifty_invitations_can_be_pending(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "inv-cap-api")
    actor.user = setup.owner
    for n in range(50):
        db_session.add(
            WorkspaceInvitation(
                workspace_id=setup.workspace_id,
                email=f"p{n}@example.com",
                role=VIEWER,
                token_hash=f"{n:064d}",
                invited_by_user_id=setup.owner.user_id,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
    await db_session.flush()

    response = await invite(client, setup, "one-more@example.com")

    assert (response.status_code, response.json()["error"]["code"]) == (422, "too_many_invitations")
    assert mailer.sent == []


async def test_expired_and_revoked_invitations_do_not_count_toward_the_cap(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "inv-cap-free-api")
    actor.user = setup.owner
    now = datetime.now(UTC)
    for n in range(50):
        db_session.add(
            WorkspaceInvitation(
                workspace_id=setup.workspace_id,
                email=f"p{n}@example.com",
                role=VIEWER,
                token_hash=f"{n:064d}",
                invited_by_user_id=setup.owner.user_id,
                expires_at=now - timedelta(days=1) if n % 2 else now + timedelta(days=1),
                revoked_at=now if n % 2 == 0 else None,
            )
        )
    await db_session.flush()

    assert (await invite(client, setup, "fits@example.com")).status_code == 201


async def test_the_answer_is_the_same_for_an_address_with_and_without_an_account(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "inv-enum-api")
    await new_user(db_session, email="has-account@example.com", verified=True)
    actor.user = setup.owner

    with_account = (await invite(client, setup, "has-account@example.com")).json()
    without = (await invite(client, setup, "no-account@example.com")).json()

    assert set(with_account) == set(without)


async def test_a_mail_failure_is_a_502_and_leaves_nothing_behind(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "inv-mailfail-api")
    actor.user = setup.owner
    client._transport.app.dependency_overrides[get_mailer] = lambda: FakeMailer(fail=True)  # type: ignore[attr-defined]

    response = await invite(client, setup)

    assert (response.status_code, response.json()["error"]["code"]) == (502, "mail_failed")
    assert actor.commits == 0  # nothing was saved: the request rolls back


# ------------------------------------------------------------------------ list and revoke


async def test_the_list_shows_only_live_pending_invitations_and_no_token(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "inv-list-api")
    other = await make_setup(db_session, "inv-list-other-api")
    actor.user = other.owner
    await invite(client, other, "elsewhere@example.com")
    actor.user = setup.owner
    for email in ("live@example.com", "gone@example.com", "old@example.com", "done@example.com"):
        await invite(client, setup, email)
    by_email = {r.email: r for r in await rows(db_session, setup)}
    by_email["gone@example.com"].revoked_at = datetime.now(UTC)
    by_email["old@example.com"].expires_at = datetime.now(UTC) - timedelta(seconds=1)
    by_email["done@example.com"].accepted_at = datetime.now(UTC)
    await db_session.flush()

    response = await client.get(f"{setup.url}/invitations")

    assert response.status_code == 200
    assert [i["email"] for i in response.json()] == ["live@example.com"]
    assert "token" not in response.text and "mhi_" not in response.text


@pytest.mark.parametrize("role", [ADVISOR, TESTER, VIEWER])
async def test_read_only_roles_cannot_list_invitations(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"inv-list-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    response = await client.get(f"{setup.url}/invitations")

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("actor_role", "invited_role", "allowed"),
    [(OWNER, "ADMIN", True), (ADMIN, "VIEWER", True), (ADMIN, "ADMIN", False)],
)
async def test_revoking_follows_the_policy(
    client: AsyncClient,
    actor: Actor,
    db_session: AsyncSession,
    actor_role: WorkspaceRole,
    invited_role: str,
    allowed: bool,
) -> None:
    setup = await make_setup(db_session, f"inv-revoke-{actor_role.value}-{invited_role}".lower())
    actor.user = setup.owner
    await invite(client, setup, role=invited_role)
    [row] = await rows(db_session, setup)
    if actor_role is not OWNER:
        actor.user = await member(db_session, setup.workspace_id, actor_role)
    actor.commits = 0

    response = await client.delete(f"{setup.url}/invitations/{row.id}")

    await db_session.refresh(row)
    if allowed:
        assert response.status_code == 204
        assert row.revoked_at is not None
        assert actor.commits == 1
    else:
        assert response.status_code == 403
        assert row.revoked_at is None
        assert actor.commits == 0


async def test_revoking_an_unknown_or_foreign_or_settled_invitation_is_a_404(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "inv-revoke-404-api")
    other = await make_setup(db_session, "inv-revoke-404-b-api")
    actor.user = other.owner
    await invite(client, other)
    [foreign] = await rows(db_session, other)
    foreign_id = foreign.id
    actor.user = setup.owner
    await invite(client, setup)
    [mine] = await rows(db_session, setup)
    mine_id = mine.id
    mine.accepted_at = datetime.now(UTC)
    await db_session.flush()

    results = [
        await client.delete(f"{setup.url}/invitations/{uuid4()}"),
        await client.delete(f"{setup.url}/invitations/{foreign_id}"),
        await client.delete(f"{setup.url}/invitations/{mine_id}"),
    ]

    assert [r.status_code for r in results] == [404, 404, 404]
    assert {r.json()["error"]["code"] for r in results} == {"invitation_not_found"}
    await db_session.refresh(foreign)
    assert foreign.revoked_at is None


# ------------------------------------------------------------------------ accepting


async def invited_token(
    client: AsyncClient,
    actor: Actor,
    setup: Setup,
    mailer: FakeMailer,
    email: str,
    role: str = "TESTER",
) -> str:
    actor.user = setup.owner
    assert (await invite(client, setup, email, role)).status_code == 201
    return mailer.last_token()


async def test_the_invited_person_joins_with_the_invited_role(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "acc-ok-api")
    token = await invited_token(client, actor, setup, mailer, "ana@example.com")
    actor.user = await new_user(db_session, email="Ana@Example.com", verified=True)
    actor.commits = 0

    response = await accept(client, token)

    assert response.status_code == 200, response.text
    assert (response.json()["workspace_id"], response.json()["role"]) == (
        str(setup.workspace_id),
        "TESTER",
    )
    info = await workspaces.get_membership(db_session, setup.workspace_id, actor.user.user_id)
    assert info is not None
    assert (info.role, info.status) == (TESTER, MemberStatus.ACTIVE)
    [row] = await rows(db_session, setup)
    assert row.accepted_at is not None
    assert actor.commits == 1
    assert (await client.get(setup.url)).status_code == 200  # and now they can enter


@pytest.mark.parametrize(
    "case", ["wrong_email", "unverified", "used", "revoked", "expired", "unknown"]
)
async def test_every_bad_token_is_the_same_404_and_creates_nothing(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer, case: str
) -> None:
    setup = await make_setup(db_session, f"acc-bad-{case}-api".replace("_", "-"))
    token = await invited_token(client, actor, setup, mailer, "ana@example.com")
    [row] = await rows(db_session, setup)
    email, verified = "ana@example.com", True
    if case == "wrong_email":
        email = "someone-else@example.com"
    elif case == "unverified":
        verified = False
    elif case == "used":
        row.accepted_at = datetime.now(UTC)
    elif case == "revoked":
        row.revoked_at = datetime.now(UTC)
    elif case == "expired":
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    elif case == "unknown":
        token = "mhi_" + "x" * 43
    await db_session.flush()
    actor.user = await new_user(db_session, email=email, verified=verified)
    actor.commits = 0

    response = await accept(client, token)

    assert (response.status_code, response.json()["error"]["code"]) == (404, "invitation_not_found")
    assert (
        await workspaces.get_membership(db_session, setup.workspace_id, actor.user.user_id) is None
    )
    assert actor.commits == 0


async def test_an_invitation_can_only_be_accepted_once(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "acc-once-api")
    token = await invited_token(client, actor, setup, mailer, "ana@example.com")
    actor.user = await new_user(db_session, email="ana@example.com", verified=True)
    assert (await accept(client, token)).status_code == 200

    assert (await accept(client, token)).status_code == 404


async def test_accepting_needs_a_signed_in_user_and_a_valid_body(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    assert (await accept(client, "mhi_x")).status_code == 401
    actor.user = await new_user(db_session, verified=True)
    assert (await client.post("/invitations/accept", json={})).status_code == 422
    assert (await client.post("/invitations/accept", json={"token": "x" * 500})).status_code == 422


async def test_a_removed_member_who_is_invited_again_gets_the_same_row_back(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "acc-again-api")
    gone = await new_user(db_session, email="back@example.com", verified=True)
    db_session.add(
        WorkspaceMember(
            workspace_id=setup.workspace_id,
            user_id=gone.user_id,
            role=ADMIN,
            status=MemberStatus.REMOVED,
        )
    )
    await db_session.flush()
    token = await invited_token(client, actor, setup, mailer, "back@example.com", "VIEWER")
    actor.user = gone

    response = await accept(client, token)

    assert response.status_code == 200
    count = await db_session.scalar(
        select(func.count())
        .select_from(WorkspaceMember)
        .where(
            WorkspaceMember.workspace_id == setup.workspace_id,
            WorkspaceMember.user_id == gone.user_id,
        )
    )
    assert count == 1
    info = await workspaces.get_membership(db_session, setup.workspace_id, gone.user_id)
    assert info is not None
    assert (info.role, info.status) == (VIEWER, MemberStatus.ACTIVE)  # the invited role, not ADMIN


async def test_a_suspended_member_cannot_come_back_through_an_invitation(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "acc-suspended-api")
    banned = await new_user(db_session, email="banned@example.com", verified=True)
    db_session.add(
        WorkspaceMember(
            workspace_id=setup.workspace_id,
            user_id=banned.user_id,
            role=VIEWER,
            status=MemberStatus.SUSPENDED,
        )
    )
    await db_session.flush()
    actor.user = setup.owner

    response = await invite(client, setup, "banned@example.com")

    assert (response.status_code, response.json()["error"]["code"]) == (
        409,
        "member_already_exists",
    )
    assert mailer.sent == []


async def test_someone_suspended_after_being_invited_cannot_join(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "acc-suspended-late-api")
    person = await new_user(db_session, email="late@example.com", verified=True)
    row = WorkspaceMember(
        workspace_id=setup.workspace_id,
        user_id=person.user_id,
        role=VIEWER,
        status=MemberStatus.REMOVED,
    )
    db_session.add(row)
    await db_session.flush()
    token = await invited_token(client, actor, setup, mailer, "late@example.com")
    row.status = MemberStatus.SUSPENDED
    await db_session.flush()
    actor.user = person

    response = await accept(client, token)

    assert (response.status_code, response.json()["error"]["code"]) == (404, "invitation_not_found")
    assert row.status is MemberStatus.SUSPENDED


@pytest.mark.parametrize("role", [ADVISOR, TESTER, VIEWER])
async def test_read_only_roles_are_refused_before_anything_else_is_looked_at(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"inv-authz-first-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    bad_body = await invite(client, setup, "not-an-email")
    unknown_id = await client.delete(f"{setup.url}/invitations/{uuid4()}")

    assert (bad_body.status_code, unknown_id.status_code) == (403, 403)


@pytest.mark.parametrize("status", [WorkspaceStatus.SUSPENDED, WorkspaceStatus.ARCHIVED])
async def test_a_workspace_that_is_not_active_takes_no_new_members(
    client: AsyncClient,
    actor: Actor,
    db_session: AsyncSession,
    mailer: FakeMailer,
    status: WorkspaceStatus,
) -> None:
    setup = await make_setup(db_session, f"inv-{status.value.lower()}-api")
    token = await invited_token(client, actor, setup, mailer, "ana@example.com")
    workspace = await db_session.get(Workspace, setup.workspace_id)
    assert workspace is not None
    workspace.status = status
    await db_session.flush()
    sent = len(mailer.sent)

    actor.user = setup.owner
    invited = await invite(client, setup, "other@example.com")
    actor.user = await new_user(db_session, email="ana@example.com", verified=True)
    accepted = await accept(client, token)

    assert (invited.status_code, accepted.status_code) == (404, 404)
    assert accepted.json()["error"]["code"] == "invitation_not_found"
    assert len(mailer.sent) == sent


async def test_line_breaks_in_names_cannot_reach_the_subject_or_add_lines(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, mailer: FakeMailer
) -> None:
    setup = await make_setup(db_session, "inv-newline-api")
    workspace = await db_session.get(Workspace, setup.workspace_id)
    assert workspace is not None
    workspace.name = "Shop\r\nBcc: evil@example.com"
    owner = await identity.get_user(db_session, setup.owner.user_id)
    assert owner is not None
    row = await db_session.get(User, owner.id)
    assert row is not None
    row.display_name = "Eve\nClick http://evil.example"
    await db_session.flush()
    actor.user = setup.owner

    assert (await invite(client, setup)).status_code == 201

    [message] = mailer.sent
    assert "\n" not in message.subject and "\r" not in message.subject
    first_line = message.text.splitlines()[0]
    assert "Eve Click http://evil.example" in first_line  # one line, not two
    assert message.text.count("evil.example") == 1
