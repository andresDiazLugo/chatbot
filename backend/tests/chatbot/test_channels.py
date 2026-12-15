from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import (
    AddWhatsAppChannel,
    ChannelAlreadyRegisteredError,
    ChannelNotFoundError,
    ChannelStatus,
    ChannelType,
    ChatbotNotFoundError,
    CreateChatbot,
)
from app.modules.plans.contract import PlanLimitExceededError
from tests.factories import create_workspace


def whatsapp(phone_number_id: str = "1234567890") -> AddWhatsAppChannel:
    return AddWhatsAppChannel(
        phone_number_id=phone_number_id,
        display_phone_number="+54 9 11 5555-0000",
        business_account_id="987654321",
    )


@pytest.mark.parametrize("phone_number_id", ["", "abc", "12 34"])
def test_invalid_phone_number_id_is_rejected(phone_number_id: str) -> None:
    with pytest.raises(ValidationError):
        whatsapp(phone_number_id)


async def new_chatbot(session: AsyncSession, workspace_id: UUID) -> UUID:
    chatbot = await contract.create_chatbot(
        session,
        workspace_id,
        CreateChatbot(name="Front desk", config=ChatbotConfig(instructions="Help customers.")),
    )
    return chatbot.id


@pytest.mark.integration
async def test_incoming_message_resolves_to_chatbot_and_workspace(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "ch-resolve")).workspace.id
    chatbot_id = await new_chatbot(db_session, workspace_id)
    channel = await contract.add_whatsapp_channel(db_session, workspace_id, chatbot_id, whatsapp())

    resolved = await contract.resolve_channel(db_session, ChannelType.WHATSAPP, "1234567890")

    assert channel.status is ChannelStatus.ACTIVE
    assert resolved is not None
    assert resolved.channel_id == channel.id
    assert resolved.chatbot_id == chatbot_id
    assert resolved.workspace_id == workspace_id


@pytest.mark.integration
async def test_unknown_channel_does_not_resolve(db_session: AsyncSession) -> None:
    assert await contract.resolve_channel(db_session, ChannelType.WHATSAPP, "000") is None


@pytest.mark.integration
async def test_same_account_id_on_another_channel_type_does_not_resolve(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "ch-type")).workspace.id
    chatbot_id = await new_chatbot(db_session, workspace_id)
    await contract.add_whatsapp_channel(db_session, workspace_id, chatbot_id, whatsapp("555"))

    assert await contract.resolve_channel(db_session, ChannelType.API, "555") is None


@pytest.mark.integration
async def test_disabled_channel_does_not_resolve(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ch-disabled")).workspace.id
    chatbot_id = await new_chatbot(db_session, workspace_id)
    channel = await contract.add_whatsapp_channel(db_session, workspace_id, chatbot_id, whatsapp())

    disabled = await contract.disable_channel(db_session, workspace_id, channel.id)

    assert disabled.status is ChannelStatus.DISABLED
    assert await contract.resolve_channel(db_session, ChannelType.WHATSAPP, "1234567890") is None


@pytest.mark.integration
async def test_a_number_cannot_be_registered_twice_even_across_workspaces(
    db_session: AsyncSession,
) -> None:
    first_id = (await create_workspace(db_session, "ch-first")).workspace.id
    second_id = (await create_workspace(db_session, "ch-second")).workspace.id
    await contract.add_whatsapp_channel(
        db_session, first_id, await new_chatbot(db_session, first_id), whatsapp()
    )

    with pytest.raises(ChannelAlreadyRegisteredError):
        await contract.add_whatsapp_channel(
            db_session, second_id, await new_chatbot(db_session, second_id), whatsapp()
        )


@pytest.mark.integration
async def test_plan_limit_on_channels_is_enforced(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ch-limit")).workspace.id
    chatbot_id = await new_chatbot(db_session, workspace_id)
    for number in ("1", "2", "3"):  # free plan allows 3
        await contract.add_whatsapp_channel(db_session, workspace_id, chatbot_id, whatsapp(number))

    with pytest.raises(PlanLimitExceededError):
        await contract.add_whatsapp_channel(db_session, workspace_id, chatbot_id, whatsapp("4"))


@pytest.mark.integration
async def test_disabled_channels_do_not_count_against_the_limit(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "ch-limit-off")).workspace.id
    chatbot_id = await new_chatbot(db_session, workspace_id)
    channels = [
        await contract.add_whatsapp_channel(db_session, workspace_id, chatbot_id, whatsapp(n))
        for n in ("1", "2", "3")
    ]
    await contract.disable_channel(db_session, workspace_id, channels[0].id)

    added = await contract.add_whatsapp_channel(db_session, workspace_id, chatbot_id, whatsapp("4"))

    assert added.status is ChannelStatus.ACTIVE


@pytest.mark.integration
async def test_channel_cannot_point_to_a_chatbot_of_another_workspace(
    db_session: AsyncSession,
) -> None:
    owner_id = (await create_workspace(db_session, "ch-owner")).workspace.id
    other_id = (await create_workspace(db_session, "ch-other")).workspace.id
    foreign_chatbot = await new_chatbot(db_session, owner_id)

    with pytest.raises(ChatbotNotFoundError):
        await contract.add_whatsapp_channel(db_session, other_id, foreign_chatbot, whatsapp())


@pytest.mark.integration
async def test_channel_of_another_workspace_cannot_be_disabled(db_session: AsyncSession) -> None:
    owner_id = (await create_workspace(db_session, "ch-dis-owner")).workspace.id
    other_id = (await create_workspace(db_session, "ch-dis-other")).workspace.id
    channel = await contract.add_whatsapp_channel(
        db_session, owner_id, await new_chatbot(db_session, owner_id), whatsapp()
    )

    with pytest.raises(ChannelNotFoundError):
        await contract.disable_channel(db_session, other_id, channel.id)
    with pytest.raises(ChannelNotFoundError):
        await contract.disable_channel(db_session, owner_id, uuid4())
