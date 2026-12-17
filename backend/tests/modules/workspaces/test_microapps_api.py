"""Micro-apps of a workspace: which exist, which are enabled, and who may switch them.

The routes live in ``chatbot/microapps_router.py`` because only the chatbot knows the manifests.
"""

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import ChannelType
from app.chatbot.registry import ManifestRegistry, get_registry
from app.modules.contacts.contract import IdentityLevel
from app.modules.workspaces import contract as workspaces
from app.modules.workspaces.contract import WorkspaceRole
from tests.fakes import microapp
from tests.modules.workspaces.conftest import Actor, make_setup, member, new_user

pytestmark = pytest.mark.integration
OWNER, ADMIN = WorkspaceRole.OWNER, WorkspaceRole.ADMIN


@pytest.fixture(autouse=True)
def two_microapps(app: FastAPI) -> None:
    registry = ManifestRegistry([microapp.manifest("echo"), microapp.manifest("books")])
    app.dependency_overrides[get_registry] = lambda: registry


async def test_the_list_shows_every_microapp_and_whether_it_is_enabled(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "apps-list-api")
    await workspaces.enable_microapp(db_session, setup.workspace_id, "books")
    actor.user = setup.owner

    response = await client.get(f"{setup.url}/microapps")

    assert response.status_code == 200
    listed = {item["key"]: item for item in response.json()}
    assert {key: item["enabled"] for key, item in listed.items()} == {"echo": False, "books": True}
    assert listed["books"]["name"] and listed["books"]["description"]
    assert actor.commits == 0


@pytest.mark.parametrize("role", list(WorkspaceRole))
async def test_every_active_member_can_list(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"apps-read-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    assert (await client.get(f"{setup.url}/microapps")).status_code == 200


@pytest.mark.parametrize("role", [OWNER, ADMIN])
async def test_owner_and_admin_can_switch_a_microapp_on_and_off(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"apps-switch-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    on = await client.put(f"{setup.url}/microapps/echo", json={"enabled": True})
    on_again = await client.put(f"{setup.url}/microapps/echo", json={"enabled": True})
    enabled_after_on = await workspaces.list_enabled_microapps(db_session, setup.workspace_id)
    off = await client.put(f"{setup.url}/microapps/echo", json={"enabled": False})
    enabled_after_off = await workspaces.list_enabled_microapps(db_session, setup.workspace_id)

    assert (on.status_code, on_again.status_code, off.status_code) == (200, 200, 200)
    assert (on.json()["key"], on.json()["enabled"], off.json()["enabled"]) == ("echo", True, False)
    assert enabled_after_on == {"echo"}
    assert enabled_after_off == frozenset()
    assert actor.commits == 3


@pytest.mark.parametrize(
    "role", [WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER]
)
async def test_the_other_roles_cannot_switch_a_microapp(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, role: WorkspaceRole
) -> None:
    setup = await make_setup(db_session, f"apps-noswitch-{role.value.lower()}-api")
    actor.user = await member(db_session, setup.workspace_id, role)

    response = await client.put(f"{setup.url}/microapps/echo", json={"enabled": True})

    assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")
    assert await workspaces.list_enabled_microapps(db_session, setup.workspace_id) == frozenset()
    assert actor.commits == 0


async def test_an_unknown_microapp_is_a_404_and_nothing_is_saved(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "apps-unknown-api")
    actor.user = setup.owner

    response = await client.put(f"{setup.url}/microapps/nope", json={"enabled": True})

    assert (response.status_code, response.json()["error"]["code"]) == (404, "microapp_not_found")
    assert actor.commits == 0


@pytest.mark.parametrize("body", [{}, {"enabled": "yes"}, {"enabled": True, "x": 1}])
async def test_the_body_must_be_exactly_a_boolean_switch(
    client: AsyncClient, actor: Actor, db_session: AsyncSession, body: dict[str, object]
) -> None:
    setup = await make_setup(db_session, "apps-body-api")
    actor.user = setup.owner

    response = await client.put(f"{setup.url}/microapps/echo", json=body)

    assert response.status_code == 422
    assert actor.commits == 0


async def test_non_members_get_404_and_switch_nothing(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "apps-outsider-api")
    actor.user = await new_user(db_session)

    listed = await client.get(f"{setup.url}/microapps")
    switched = await client.put(f"{setup.url}/microapps/echo", json={"enabled": True})

    assert (listed.status_code, switched.status_code) == (404, 404)
    assert await workspaces.list_enabled_microapps(db_session, setup.workspace_id) == frozenset()


async def test_switching_one_workspace_does_not_touch_another(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    mine = await make_setup(db_session, "apps-iso-a-api")
    theirs = await make_setup(db_session, "apps-iso-b-api")
    actor.user = mine.owner

    await client.put(f"{mine.url}/microapps/echo", json={"enabled": True})

    assert await workspaces.list_enabled_microapps(db_session, theirs.workspace_id) == frozenset()
    actor.user = theirs.owner
    listed = await client.get(f"{theirs.url}/microapps")
    assert {item["enabled"] for item in listed.json()} == {False}


async def test_switching_off_takes_the_tools_away_from_the_chatbot(
    client: AsyncClient, actor: Actor, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "apps-tools-api")
    actor.user = setup.owner
    registry = ManifestRegistry([microapp.manifest("echo")])
    config = ChatbotConfig(instructions="Help.", enabled_tools=("echo.say",))

    def tools() -> list[str]:
        return [
            t.full_name
            for t in registry.available_tools(
                config,
                enabled_microapps=enabled,
                channel=ChannelType.WEB_WIDGET,
                identity_level=IdentityLevel.ANONYMOUS,
            )
        ]

    await client.put(f"{setup.url}/microapps/echo", json={"enabled": True})
    enabled = await workspaces.list_enabled_microapps(db_session, setup.workspace_id)
    assert tools() == ["echo.say"]

    await client.put(f"{setup.url}/microapps/echo", json={"enabled": False})
    enabled = await workspaces.list_enabled_microapps(db_session, setup.workspace_id)
    assert tools() == []
