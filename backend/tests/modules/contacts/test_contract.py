import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.contacts import contract
from app.modules.contacts.contract import (
    ContactChannel,
    FindOrCreateContact,
    IdentityLevel,
    VerificationMethod,
)
from tests.factories import create_workspace


def whatsapp_contact(
    phone: str = "5491155550000",
    level: IdentityLevel = IdentityLevel.VERIFIED,
    method: VerificationMethod | None = VerificationMethod.CHANNEL,
) -> FindOrCreateContact:
    return FindOrCreateContact(
        channel=ContactChannel.WHATSAPP,
        external_id=phone,
        identity_level=level,
        verification_method=method,
        display_name="Juan",
    )


def test_empty_external_id_is_rejected() -> None:
    with pytest.raises(ValidationError):
        whatsapp_contact(phone="")


def test_verified_identity_needs_a_verification_method() -> None:
    with pytest.raises(ValidationError, match="verification_method"):
        whatsapp_contact(method=None)


@pytest.mark.integration
async def test_first_message_creates_the_contact(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ct-new")).workspace.id

    contact = await contract.find_or_create_contact(db_session, workspace_id, whatsapp_contact())

    assert contact.created is True
    assert contact.display_name == "Juan"
    assert contact.identity_level is IdentityLevel.VERIFIED


@pytest.mark.integration
async def test_same_identity_returns_the_same_contact(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ct-same")).workspace.id
    first = await contract.find_or_create_contact(db_session, workspace_id, whatsapp_contact())

    again = await contract.find_or_create_contact(db_session, workspace_id, whatsapp_contact())

    assert again.id == first.id
    assert again.created is False


@pytest.mark.integration
async def test_same_phone_is_a_different_contact_in_another_workspace(
    db_session: AsyncSession,
) -> None:
    first_ws = (await create_workspace(db_session, "ct-ws-one")).workspace.id
    second_ws = (await create_workspace(db_session, "ct-ws-two")).workspace.id

    first = await contract.find_or_create_contact(db_session, first_ws, whatsapp_contact())
    second = await contract.find_or_create_contact(db_session, second_ws, whatsapp_contact())

    assert first.id != second.id
    assert second.workspace_id == second_ws


@pytest.mark.integration
async def test_identity_level_is_raised_but_never_lowered(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ct-level")).workspace.id
    declared = whatsapp_contact(level=IdentityLevel.DECLARED, method=None)
    await contract.find_or_create_contact(db_session, workspace_id, declared)

    raised = await contract.find_or_create_contact(db_session, workspace_id, whatsapp_contact())
    after = await contract.find_or_create_contact(db_session, workspace_id, declared)

    assert raised.identity_level is IdentityLevel.VERIFIED
    assert after.identity_level is IdentityLevel.VERIFIED


@pytest.mark.integration
async def test_contact_of_another_workspace_is_not_visible(db_session: AsyncSession) -> None:
    owner_ws = (await create_workspace(db_session, "ct-owner")).workspace.id
    other_ws = (await create_workspace(db_session, "ct-other")).workspace.id
    contact = await contract.find_or_create_contact(db_session, owner_ws, whatsapp_contact())

    assert await contract.get_contact(db_session, other_ws, contact.id) is None
    assert await contract.get_contact(db_session, owner_ws, contact.id) is not None
