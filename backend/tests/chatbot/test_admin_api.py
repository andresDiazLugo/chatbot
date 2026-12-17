"""The admin API of chatbots: who may read and write, what it returns, what it keeps."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import CreateChatbot
from app.main import create_app
from app.modules.identity import contract as identity
from app.modules.identity.contract import AuthenticatedUser, CreateUser, current_user
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole
from app.modules.workspaces.models import WorkspaceMember
from app.shared.database import get_session
from tests.factories import create_workspace

pytestmark = pytest.mark.integration

CONFIG: dict[str, Any] = {"prompt": {"role": "Shop assistant."}, "instructions": "Be kind."}


class Actor:
    """The logged-in user for the next requests."""

    def __init__(self) -> None:
        self.user: AuthenticatedUser | None = None
        self.commits = 0


@pytest.fixture
def actor() -> Actor:
    return Actor()


@pytest.fixture
async def client(db_session: AsyncSession, actor: Actor) -> AsyncIterator[AsyncClient]:
    app = create_app()
    real_commit = db_session.commit

    async def counting() -> None:
        actor.commits += 1
        await real_commit()

    db_session.commit = counting  # type: ignore[method-assign]

    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _user() -> AuthenticatedUser:
        if actor.user is None:
            from app.modules.identity.contract import NotAuthenticatedError

            raise NotAuthenticatedError("Authentication required")
        return actor.user

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[current_user] = _user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client


async def member(
    session: AsyncSession,
    workspace_id: UUID,
    role: WorkspaceRole,
    status: MemberStatus = MemberStatus.ACTIVE,
) -> AuthenticatedUser:
    user = await identity.create_user(
        session, CreateUser(display_name=role.value, locale="es-AR", timezone="UTC")
    )
    session.add(
        WorkspaceMember(workspace_id=workspace_id, user_id=user.id, role=role, status=status)
    )
    await session.flush()
    return AuthenticatedUser(user_id=user.id, session_id=uuid4())


class Setup:
    def __init__(self, workspace_id: UUID, chatbot_id: UUID, owner: AuthenticatedUser) -> None:
        self.workspace_id = workspace_id
        self.chatbot_id = chatbot_id
        self.owner = owner
        self.base = f"/workspaces/{workspace_id}/chatbots"

    def one(self, suffix: str = "") -> str:
        return f"{self.base}/{self.chatbot_id}{suffix}"


async def make_setup(session: AsyncSession, slug: str) -> Setup:
    created = await create_workspace(session, slug)
    chatbot = await chatbots.create_chatbot(
        session,
        created.workspace.id,
        CreateChatbot(name="Bot", config=ChatbotConfig(instructions="Help customers.")),
        None,
    )
    owner = AuthenticatedUser(user_id=created.owner_user_id, session_id=uuid4())
    return Setup(created.workspace.id, chatbot.id, owner)


# ------------------------------------------------------------------------ authorization


@pytest.mark.parametrize("role", [WorkspaceRole.OWNER, WorkspaceRole.ADMIN])
async def test_owner_and_admin_can_write(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"cb-write-{role.value.lower()}")
    actor.user = await member(db_session, setup.workspace_id, role)

    created = await client.post(setup.base, json={"name": "Second", "config": CONFIG})
    assert created.status_code == 201, created.text
    assert created.json()["draft_version"] == 1
    assert created.json()["published_version"] is None
    saved = await client.put(setup.one("/draft"), json=CONFIG)
    assert saved.status_code == 200, saved.text
    assert saved.json()["draft_version"] == 2
    published = await client.post(setup.one("/publish"))
    assert published.status_code == 200
    assert published.json()["published_version"] == 2
    restored = await client.post(setup.one("/versions/1/restore"))
    assert restored.status_code == 200
    assert restored.json()["draft_version"] == 3


@pytest.mark.parametrize(
    "role", [WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER]
)
async def test_other_members_can_read_but_not_write(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"cb-read-{role.value.lower()}")
    actor.user = await member(db_session, setup.workspace_id, role)

    assert (await client.get(setup.base)).status_code == 200
    assert (await client.get(setup.one())).status_code == 200
    assert (await client.get(setup.one("/versions"))).status_code == 200
    writes = [
        await client.post(setup.base, json={"name": "X", "config": CONFIG}),
        await client.put(setup.one("/draft"), json=CONFIG),
        await client.post(setup.one("/publish")),
        await client.post(setup.one("/versions/1/restore")),
    ]
    assert [response.status_code for response in writes] == [403] * 4
    assert all(response.json()["error"]["code"] == "forbidden" for response in writes)
    info = await chatbots.get_chatbot(db_session, setup.workspace_id, setup.chatbot_id)
    assert info is not None
    assert (info.draft_version, info.published_version) == (1, None)


async def test_non_member_gets_404_everywhere(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-outsider")
    actor.user = (await make_setup(db_session, "cb-outsider-b")).owner

    responses = [
        await client.get(setup.base),
        await client.post(setup.base, json={"name": "X", "config": CONFIG}),
        await client.get(setup.one()),
        await client.get(setup.one("/versions")),
        await client.put(setup.one("/draft"), json=CONFIG),
        await client.post(setup.one("/publish")),
        await client.post(setup.one("/versions/1/restore")),
    ]
    assert [response.status_code for response in responses] == [404] * 7
    assert {response.json()["error"]["code"] for response in responses} == {"workspace_not_found"}


@pytest.mark.parametrize(
    "status", [MemberStatus.INVITED, MemberStatus.SUSPENDED, MemberStatus.REMOVED]
)
async def test_a_member_who_is_not_active_gets_404(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, status: MemberStatus
) -> None:
    setup = await make_setup(db_session, f"cb-status-{status.value.lower()}")
    actor.user = await member(db_session, setup.workspace_id, WorkspaceRole.ADMIN, status)

    assert (await client.get(setup.base)).status_code == 404


async def test_the_chatbot_of_another_workspace_is_404_on_every_route(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    mine = await make_setup(db_session, "cb-iso-a")
    theirs = await make_setup(db_session, "cb-iso-b")
    actor.user = mine.owner
    url = f"{mine.base}/{theirs.chatbot_id}"

    responses = [
        await client.get(url),
        await client.get(f"{url}/versions"),
        await client.put(f"{url}/draft", json=CONFIG),
        await client.post(f"{url}/publish"),
        await client.post(f"{url}/versions/1/restore"),
    ]
    assert [response.status_code for response in responses] == [404] * 5
    assert {response.json()["error"]["code"] for response in responses} == {"chatbot_not_found"}
    untouched = await chatbots.get_chatbot(db_session, theirs.workspace_id, theirs.chatbot_id)
    assert untouched is not None
    assert (untouched.draft_version, untouched.published_version) == (1, None)
    assert [c.id for c in await chatbots.list_chatbots(db_session, mine.workspace_id)] == [
        mine.chatbot_id
    ]


async def test_unauthenticated_is_401(client: AsyncClient, db_session: AsyncSession) -> None:
    setup = await make_setup(db_session, "cb-anon")

    assert (await client.get(setup.base)).status_code == 401
    assert (await client.post(setup.one("/publish"))).status_code == 401


# ------------------------------------------------------------------------ behavior


async def test_the_list_has_only_this_workspaces_chatbots(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    mine = await make_setup(db_session, "cb-list-a")
    await make_setup(db_session, "cb-list-b")
    actor.user = mine.owner

    response = await client.get(mine.base)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [str(mine.chatbot_id)]
    assert response.json()[0]["workspace_id"] == str(mine.workspace_id)


async def test_versions_come_newest_first_with_their_config_and_author(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-versions")
    actor.user = setup.owner
    await client.put(setup.one("/draft"), json=CONFIG)
    await client.post(setup.one("/publish"))

    response = await client.get(setup.one("/versions"))

    versions = response.json()
    assert [(v["version_number"], v["state"]) for v in versions] == [
        (2, "PUBLISHED"),
        (1, "RETIRED"),
    ]
    assert versions[0]["config"]["prompt"]["role"] == "Shop assistant."
    assert versions[0]["created_by_user_id"] == str(setup.owner.user_id)


async def test_the_author_of_a_created_chatbot_is_the_caller(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-author")
    actor.user = setup.owner

    created = await client.post(setup.base, json={"name": "Mine", "config": CONFIG})

    versions = await chatbots.list_versions(
        db_session, setup.workspace_id, UUID(created.json()["id"])
    )
    assert versions[0].created_by_user_id == setup.owner.user_id


async def test_publishing_without_a_draft_is_a_409_with_its_code(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-nodraft")
    actor.user = setup.owner
    await client.post(setup.one("/publish"))

    again = await client.post(setup.one("/publish"))

    assert again.status_code == 409
    assert again.json()["error"]["code"] == "chatbot_no_draft"


async def test_unknown_tools_and_missing_versions_have_their_own_codes(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-errors")
    actor.user = setup.owner

    tools = await client.put(setup.one("/draft"), json={**CONFIG, "enabled_tools": ["no.such"]})
    missing = await client.post(setup.one("/versions/99/restore"))

    assert (tools.status_code, tools.json()["error"]["code"]) == (422, "chatbot_unknown_tools")
    assert (missing.status_code, missing.json()["error"]["code"]) == (
        404,
        "chatbot_version_not_found",
    )


@pytest.mark.parametrize(
    "body",
    [{}, {"instructions": ""}, {"prompt": {"mood": "calm"}, "instructions": "x"}],
)
async def test_a_config_without_text_or_with_unknown_fields_is_a_422_that_hides_the_input(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, body: dict[str, Any]
) -> None:
    setup = await make_setup(db_session, "cb-invalid")
    actor.user = setup.owner

    response = await client.put(setup.one("/draft"), json=body)

    assert response.status_code == 422
    assert "calm" not in response.text
    info = await chatbots.get_chatbot(db_session, setup.workspace_id, setup.chatbot_id)
    assert info is not None
    assert info.draft_version == 1


async def test_a_body_over_the_limit_is_a_413_even_without_content_length(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-big")
    actor.user = setup.owner
    huge = b'{"instructions": "' + b"x" * 70_000 + b'"}'

    async def chunks() -> AsyncIterator[bytes]:
        yield huge[:30_000]
        yield huge[30_000:]

    declared = await client.put(setup.one("/draft"), content=huge)
    streamed = await client.put(
        setup.one("/draft"), content=chunks(), headers={"content-type": "application/json"}
    )

    assert declared.status_code == 413
    assert streamed.status_code == 413
    assert streamed.json()["error"]["code"] == "body_too_large"


async def test_the_body_is_not_read_for_someone_who_may_not_write(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-order")
    actor.user = await member(db_session, setup.workspace_id, WorkspaceRole.VIEWER)

    response = await client.put(setup.one("/draft"), content=b"x" * 70_000)

    assert response.status_code == 403


async def test_every_write_commits(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-commit")
    actor.user = setup.owner

    steps = [
        client.post(setup.base, json={"name": "New", "config": CONFIG}),
        client.put(setup.one("/draft"), json=CONFIG),
        client.post(setup.one("/versions/1/restore")),
        client.post(setup.one("/publish")),
    ]
    for step in steps:
        before = actor.commits
        response = await step
        assert response.status_code in (200, 201), response.text
        assert actor.commits == before + 1


async def test_reads_do_not_commit(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "cb-readonly")
    actor.user = setup.owner

    await client.get(setup.base)
    await client.get(setup.one())
    await client.get(setup.one("/versions"))

    assert actor.commits == 0


async def test_a_workspace_deleted_during_the_request_is_a_404_not_a_500(
    client: AsyncClient,
    actor: Actor,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The plan check raises the workspaces module's own not-found error."""
    from app.chatbot import service
    from app.modules.workspaces import contract as workspaces

    async def gone(*args: object, **kwargs: object) -> None:
        raise workspaces.WorkspaceNotFoundError("Workspace not found")

    setup = await make_setup(db_session, "cb-gone")
    actor.user = setup.owner
    monkeypatch.setattr(service, "create_chatbot", gone)

    response = await client.post(setup.base, json={"name": "X", "config": CONFIG})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "workspace_not_found"
