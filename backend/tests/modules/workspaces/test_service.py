from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.workspaces import contract
from app.modules.workspaces.contract import (
    CreateWorkspace,
    MemberStatus,
    SlugAlreadyTakenError,
    WorkspaceRole,
)

pytestmark = pytest.mark.integration


def new_workspace(slug: str) -> CreateWorkspace:
    return CreateWorkspace(
        name="Barber Shop",
        slug=slug,
        timezone="America/Argentina/Buenos_Aires",
        locale="es-AR",
        currency="ARS",
        owner_display_name="Gabriel",
    )


async def test_creating_a_workspace_makes_its_owner_an_active_member(
    db_session: AsyncSession,
) -> None:
    created = await contract.create_workspace_with_owner(db_session, new_workspace("shop-one"))

    membership = await contract.get_membership(
        db_session, created.workspace.id, created.owner_user_id
    )

    assert created.workspace.slug == "shop-one"
    assert created.workspace.plan_key == "free"
    assert membership is not None
    assert membership.role is WorkspaceRole.OWNER
    assert membership.status is MemberStatus.ACTIVE


async def test_slug_must_be_unique(db_session: AsyncSession) -> None:
    await contract.create_workspace_with_owner(db_session, new_workspace("shop-two"))

    with pytest.raises(SlugAlreadyTakenError):
        await contract.create_workspace_with_owner(db_session, new_workspace("shop-two"))


async def test_membership_is_not_visible_from_another_workspace(
    db_session: AsyncSession,
) -> None:
    first = await contract.create_workspace_with_owner(db_session, new_workspace("shop-three"))
    second = await contract.create_workspace_with_owner(db_session, new_workspace("shop-four"))

    membership = await contract.get_membership(db_session, second.workspace.id, first.owner_user_id)

    assert membership is None


async def test_unknown_workspace_returns_none(db_session: AsyncSession) -> None:
    assert await contract.get_workspace(db_session, uuid4()) is None


async def test_enabled_microapps_are_listed_per_workspace(db_session: AsyncSession) -> None:
    first = await contract.create_workspace_with_owner(db_session, new_workspace("shop-apps"))
    second = await contract.create_workspace_with_owner(db_session, new_workspace("shop-noapps"))

    await contract.enable_microapp(db_session, first.workspace.id, "appointments")
    await contract.enable_microapp(db_session, first.workspace.id, "appointments")  # idempotent

    assert await contract.list_enabled_microapps(db_session, first.workspace.id) == frozenset(
        {"appointments"}
    )
    assert await contract.list_enabled_microapps(db_session, second.workspace.id) == frozenset()
