"""The admin API of web channels: who may read and write, and what it returns."""

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import AddWebChannel, CreateChatbot
from app.chatbot.widget.settings import DEFAULT_SETTINGS
from app.main import create_app
from app.modules.identity import contract as identity
from app.modules.identity.contract import AuthenticatedUser, CreateUser, current_user
from app.modules.plans import contract as plans
from app.modules.workspaces import contract as workspaces
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole
from app.modules.workspaces.models import WorkspaceMember
from app.shared.database import get_session
from tests.factories import create_workspace

pytestmark = pytest.mark.integration

ORIGIN = "https://shop.example.com"
SETTINGS_JSON: dict[str, Any] = DEFAULT_SETTINGS.model_dump(mode="json")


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
        self.base = f"/workspaces/{workspace_id}"


async def make_setup(session: AsyncSession, slug: str) -> Setup:
    created = await create_workspace(session, slug)
    chatbot = await chatbots.create_chatbot(
        session,
        created.workspace.id,
        CreateChatbot(name="Bot", config=ChatbotConfig(instructions="Help customers.")),
    )
    owner = AuthenticatedUser(user_id=created.owner_user_id, session_id=uuid4())
    return Setup(created.workspace.id, chatbot.id, owner)


async def make_channel(session: AsyncSession, setup: Setup) -> chatbots.WebChannelInfo:
    return await chatbots.add_web_channel(
        session, setup.workspace_id, setup.chatbot_id, AddWebChannel(allowed_origins=(ORIGIN,))
    )


def create_url(setup: Setup) -> str:
    return f"{setup.base}/chatbots/{setup.chatbot_id}/web-channels"


def channel_url(setup: Setup, channel_id: UUID, suffix: str = "") -> str:
    return f"{setup.base}/web-channels/{channel_id}{suffix}"


RULES = [
    {"name": "Home", "url_pattern": "/", "context": "Welcome page."},
    {"name": "Services", "url_pattern": "/services/**", "context": "PRIVATE services notes"},
]


# ------------------------------------------------------------------------ authorization


@pytest.mark.parametrize("role", [WorkspaceRole.OWNER, WorkspaceRole.ADMIN])
async def test_owner_and_admin_can_write(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"adm-write-{role.value.lower()}")
    actor.user = await member(db_session, setup.workspace_id, role)

    created = await client.post(create_url(setup), json={"allowed_origins": [ORIGIN]})
    assert created.status_code == 201, created.text
    channel_id = created.json()["id"]
    assert created.json()["public_key"].startswith("pk_")

    patched = await client.patch(
        f"{setup.base}/web-channels/{channel_id}", json={"allowed_origins": [ORIGIN + ":8443"]}
    )
    assert patched.status_code == 200
    assert patched.json()["allowed_origins"] == [ORIGIN + ":8443"]
    put = await client.put(
        f"{setup.base}/web-channels/{channel_id}/page-rules", json={"rules": RULES}
    )
    assert put.status_code == 200
    rotated = await client.post(f"{setup.base}/web-channels/{channel_id}/rotate-key")
    assert rotated.status_code == 200
    assert rotated.json()["public_key"] != created.json()["public_key"]


@pytest.mark.parametrize(
    "role", [WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER]
)
async def test_other_members_can_read_but_not_write(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"adm-read-{role.value.lower()}")
    channel = await make_channel(db_session, setup)
    actor.user = await member(db_session, setup.workspace_id, role)

    assert (await client.get(channel_url(setup, channel.id))).status_code == 200
    assert (await client.get(channel_url(setup, channel.id, "/page-rules"))).status_code == 200
    writes = [
        await client.post(create_url(setup), json={"allowed_origins": [ORIGIN]}),
        await client.patch(channel_url(setup, channel.id), json={"allowed_origins": [ORIGIN]}),
        await client.put(channel_url(setup, channel.id, "/page-rules"), json={"rules": []}),
        await client.post(channel_url(setup, channel.id, "/rotate-key")),
    ]
    assert [response.status_code for response in writes] == [403, 403, 403, 403]
    assert all(response.json()["error"]["code"] == "forbidden" for response in writes)
    unchanged = await chatbots.get_web_channel(db_session, setup.workspace_id, channel.id)
    assert unchanged.public_key == channel.public_key


async def test_non_member_gets_404_everywhere(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-outsider")
    channel = await make_channel(db_session, setup)
    other = await make_setup(db_session, "adm-outsider-b")
    actor.user = other.owner

    responses = [
        await client.get(channel_url(setup, channel.id)),
        await client.get(channel_url(setup, channel.id, "/page-rules")),
        await client.post(create_url(setup), json={"allowed_origins": [ORIGIN]}),
        await client.post(channel_url(setup, channel.id, "/rotate-key")),
    ]
    assert [response.status_code for response in responses] == [404, 404, 404, 404]
    assert {response.json()["error"]["code"] for response in responses} == {"workspace_not_found"}


@pytest.mark.parametrize(
    "status", [MemberStatus.INVITED, MemberStatus.SUSPENDED, MemberStatus.REMOVED]
)
async def test_a_member_who_is_not_active_gets_404(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, status: MemberStatus
) -> None:
    setup = await make_setup(db_session, f"adm-status-{status.value.lower()}")
    channel = await make_channel(db_session, setup)
    actor.user = await member(db_session, setup.workspace_id, WorkspaceRole.ADMIN, status)

    assert (await client.get(channel_url(setup, channel.id))).status_code == 404


async def test_other_workspace_channel_and_chatbot_guessed_ids_are_404(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    mine = await make_setup(db_session, "adm-iso-a")
    theirs = await make_setup(db_session, "adm-iso-b")
    their_channel = await make_channel(db_session, theirs)
    actor.user = mine.owner

    responses = [
        await client.get(channel_url(mine, their_channel.id)),
        await client.patch(
            channel_url(mine, their_channel.id), json={"allowed_origins": ["https://evil.test"]}
        ),
        await client.get(channel_url(mine, their_channel.id, "/page-rules")),
        await client.put(channel_url(mine, their_channel.id, "/page-rules"), json={"rules": RULES}),
        await client.post(channel_url(mine, their_channel.id, "/rotate-key")),
        await client.post(
            f"{mine.base}/chatbots/{theirs.chatbot_id}/web-channels",
            json={"allowed_origins": [ORIGIN]},
        ),
    ]
    assert [response.status_code for response in responses] == [404] * 6
    untouched = await chatbots.get_web_channel(db_session, theirs.workspace_id, their_channel.id)
    assert untouched.allowed_origins == (ORIGIN,)
    assert untouched.public_key == their_channel.public_key


async def test_unauthenticated_is_401(client: AsyncClient, db_session: AsyncSession) -> None:
    setup = await make_setup(db_session, "adm-anon")
    channel = await make_channel(db_session, setup)

    response = await client.get(channel_url(setup, channel.id))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


# -------------------------------------------------------------------------- validation


@pytest.mark.parametrize(
    "body",
    [
        {"allowed_origins": []},
        {"allowed_origins": ["https://*.example.com"]},
        {"allowed_origins": ["https://shop.example.com/path"]},
        {"allowed_origins": ["https://a\u0000.com"]},
        {"allowed_origins": [ORIGIN], "extra": 1},
        {"allowed_origins": [f"https://s{i}.example.com" for i in range(21)]},
        {"allowed_origins": [ORIGIN], "settings": {"appearance": {"colors": {"primary": "red"}}}},
    ],
)
async def test_invalid_body_is_422_with_details_and_no_input_echo(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, body: dict[str, Any]
) -> None:
    setup = await make_setup(db_session, "adm-422")
    actor.user = setup.owner

    response = await client.post(create_url(setup), json=body)

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert "wildcard" not in response.text
    assert "red" not in json.dumps(response.json()["detail"]).replace("required", "")


async def test_invalid_settings_color_names_the_field(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-422-loc")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner
    settings = json.loads(json.dumps(SETTINGS_JSON))
    settings["appearance"]["colors"]["primary"] = "not-a-color"

    response = await client.patch(channel_url(setup, channel.id), json={"settings": settings})

    assert response.status_code == 422
    assert "primary" in json.dumps(response.json()["detail"][0]["loc"])
    assert "not-a-color" not in response.text


@pytest.mark.parametrize("text", ["a\u0000b", "a\udcffb"])
async def test_nul_and_surrogate_in_a_rule_are_422_never_500(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, text: str
) -> None:
    setup = await make_setup(db_session, "adm-nul")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner
    body = json.dumps({"rules": [{"name": "x", "url_pattern": "/", "context": text}]})

    response = await client.put(
        channel_url(setup, channel.id, "/page-rules"),
        content=body.encode("utf-8", errors="surrogatepass"),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422


async def test_more_than_fifty_rules_is_422(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-51")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner
    rules = [{"name": f"r{i}", "url_pattern": f"/p{i}"} for i in range(51)]

    response = await client.put(
        channel_url(setup, channel.id, "/page-rules"), json={"rules": rules}
    )

    assert response.status_code == 422
    assert (await client.get(channel_url(setup, channel.id, "/page-rules"))).json() == []


async def test_oversized_body_is_413(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-413")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner

    response = await client.put(
        channel_url(setup, channel.id, "/page-rules"), content=b'{"rules": "' + b"a" * 2_000_000
    )

    assert response.status_code == 413


async def test_plan_limit_on_channels_is_reported(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-plan")
    actor.user = setup.owner
    workspace = await workspaces.get_workspace(db_session, setup.workspace_id)
    assert workspace is not None
    limit = await plans.get_limit(db_session, workspace.plan_key, "channels")
    assert limit is not None
    for _ in range(limit):
        created = await client.post(create_url(setup), json={"allowed_origins": [ORIGIN]})
        assert created.status_code == 201

    over = await client.post(create_url(setup), json={"allowed_origins": [ORIGIN]})

    assert over.status_code == 403
    assert over.json()["error"]["code"] == "plan_limit_exceeded"


# ----------------------------------------------------------------------------- behavior


async def test_put_page_rules_replaces_and_orders(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-rules")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner
    url = channel_url(setup, channel.id, "/page-rules")

    first = await client.put(url, json={"rules": RULES})
    assert [rule["name"] for rule in first.json()] == ["Home", "Services"]
    assert [rule["position"] for rule in first.json()] == [0, 1]

    second = await client.put(url, json={"rules": list(reversed(RULES))[:1]})
    assert [rule["name"] for rule in second.json()] == ["Services"]
    assert [rule["name"] for rule in (await client.get(url)).json()] == ["Services"]


async def test_admin_read_includes_context_public_config_does_not(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-context")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner
    await client.put(channel_url(setup, channel.id, "/page-rules"), json={"rules": RULES})

    admin = await client.get(channel_url(setup, channel.id, "/page-rules"))
    public = await client.get(
        "/widget/v1/config", params={"key": channel.public_key}, headers={"Origin": ORIGIN}
    )

    assert "PRIVATE services notes" in admin.text
    assert public.status_code == 200
    assert "PRIVATE" not in public.text


async def test_patch_updates_only_what_is_sent(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-patch")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner
    settings = json.loads(json.dumps(SETTINGS_JSON))
    settings["appearance"]["colors"]["primary"] = "#112233"

    response = await client.patch(channel_url(setup, channel.id), json={"settings": settings})

    assert response.status_code == 200
    assert response.json()["settings"]["appearance"]["colors"]["primary"] == "#112233"
    assert response.json()["allowed_origins"] == [ORIGIN]
    public = await client.get(
        "/widget/v1/config", params={"key": channel.public_key}, headers={"Origin": ORIGIN}
    )
    assert public.json()["appearance"]["colors"]["primary"] == "#112233"


async def test_rotate_key_old_key_stops_working_in_public_api(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-rotate")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner

    rotated = await client.post(channel_url(setup, channel.id, "/rotate-key"))

    new_key = rotated.json()["public_key"]
    old = await client.get(
        "/widget/v1/config", params={"key": channel.public_key}, headers={"Origin": ORIGIN}
    )
    new = await client.get("/widget/v1/config", params={"key": new_key}, headers={"Origin": ORIGIN})
    assert (old.status_code, new.status_code) == (404, 200)


async def test_dashboard_preflight_allows_patch_and_put(client: AsyncClient) -> None:
    for method in ("PATCH", "PUT"):
        response = await client.options(
            "/workspaces/" + str(uuid4()) + "/web-channels/" + str(uuid4()),
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": method},
        )
        assert response.status_code == 200
        assert method in response.headers["access-control-allow-methods"]


async def test_every_write_commits_once(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-commit")
    actor.user = setup.owner
    created = await client.post(create_url(setup), json={"allowed_origins": [ORIGIN]})
    assert created.status_code == 201, created.text
    assert actor.commits == 1
    channel_id = UUID(created.json()["id"])

    steps = [
        client.patch(channel_url(setup, channel_id), json={"allowed_origins": [ORIGIN]}),
        client.post(channel_url(setup, channel_id, "/rotate-key")),
        client.put(channel_url(setup, channel_id, "/page-rules"), json={"rules": RULES}),
    ]
    for step in steps:
        before = actor.commits
        response = await step
        assert response.status_code == 200, response.text
        assert actor.commits == before + 1


async def test_reads_do_not_commit(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "adm-readonly")
    channel = await make_channel(db_session, setup)
    actor.user = setup.owner

    await client.get(channel_url(setup, channel.id))
    await client.get(channel_url(setup, channel.id, "/page-rules"))

    assert actor.commits == 0
