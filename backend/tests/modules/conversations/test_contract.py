from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.conversations import contract
from app.modules.conversations.contract import (
    AuthorType,
    ConversationNotFoundError,
    DeliveryStatus,
    Direction,
    RecordInboundMessage,
    TextContent,
)
from tests.factories import create_workspace


def test_empty_text_is_rejected() -> None:
    with pytest.raises(ValidationError):
        TextContent(text="")


def inbound(
    workspace_id: UUID,
    channel_id: UUID,
    provider_message_id: str = "wamid.1",
    text: str = "Hola",
    party: str = "5491155550000",
) -> RecordInboundMessage:
    return RecordInboundMessage(
        workspace_id=workspace_id,
        chatbot_id=CHATBOT_ID,
        channel_id=channel_id,
        party_external_id=party,
        contact_id=None,
        provider_message_id=provider_message_id,
        content=TextContent(text=text),
    )


CHATBOT_ID = uuid4()  # stored by id only: no foreign key across modules


@pytest.mark.integration
async def test_first_message_opens_a_conversation(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "cv-open")).workspace.id

    result = await contract.record_inbound_message(db_session, inbound(workspace_id, uuid4()))

    assert result.duplicate is False
    messages = await contract.list_recent_messages(db_session, workspace_id, result.conversation_id)
    assert [(m.direction, m.author_type, m.content) for m in messages] == [
        (Direction.INBOUND, AuthorType.PARTY, TextContent(text="Hola"))
    ]


@pytest.mark.integration
async def test_next_message_from_the_same_party_joins_the_conversation(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "cv-join")).workspace.id
    channel_id = uuid4()
    first = await contract.record_inbound_message(db_session, inbound(workspace_id, channel_id))

    second = await contract.record_inbound_message(
        db_session, inbound(workspace_id, channel_id, "wamid.2", "Quiero un turno")
    )
    other_party = await contract.record_inbound_message(
        db_session, inbound(workspace_id, channel_id, "wamid.3", party="5491100000000")
    )

    assert second.conversation_id == first.conversation_id
    assert other_party.conversation_id != first.conversation_id


@pytest.mark.integration
async def test_duplicate_delivery_is_ignored(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "cv-dup")).workspace.id
    channel_id = uuid4()
    first = await contract.record_inbound_message(db_session, inbound(workspace_id, channel_id))

    retry = await contract.record_inbound_message(db_session, inbound(workspace_id, channel_id))

    assert retry.duplicate is True
    assert retry.message_id == first.message_id
    messages = await contract.list_recent_messages(db_session, workspace_id, first.conversation_id)
    assert len(messages) == 1


@pytest.mark.integration
async def test_same_provider_id_on_another_channel_is_not_a_duplicate(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "cv-dup-ch")).workspace.id
    await contract.record_inbound_message(db_session, inbound(workspace_id, uuid4()))

    other = await contract.record_inbound_message(db_session, inbound(workspace_id, uuid4()))

    assert other.duplicate is False


@pytest.mark.integration
async def test_outbound_reply_is_pending_until_sent(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "cv-out")).workspace.id
    received = await contract.record_inbound_message(db_session, inbound(workspace_id, uuid4()))

    reply = await contract.record_outbound_message(
        db_session, workspace_id, received.conversation_id, TextContent(text="¡Hola!")
    )
    sent = await contract.mark_message_sent(db_session, workspace_id, reply.id, "wamid.out")

    assert reply.delivery_status is DeliveryStatus.PENDING
    assert sent.delivery_status is DeliveryStatus.SENT
    messages = await contract.list_recent_messages(
        db_session, workspace_id, received.conversation_id
    )
    assert [m.direction for m in messages] == [Direction.INBOUND, Direction.OUTBOUND]


@pytest.mark.integration
async def test_recent_messages_are_the_latest_in_chronological_order(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "cv-recent")).workspace.id
    channel_id = uuid4()
    for number in range(1, 5):
        result = await contract.record_inbound_message(
            db_session, inbound(workspace_id, channel_id, f"wamid.{number}", f"m{number}")
        )

    messages = await contract.list_recent_messages(
        db_session, workspace_id, result.conversation_id, limit=2
    )

    assert [m.content.text for m in messages] == ["m3", "m4"]


@pytest.mark.integration
async def test_conversation_of_another_workspace_is_not_reachable(
    db_session: AsyncSession,
) -> None:
    owner_ws = (await create_workspace(db_session, "cv-owner")).workspace.id
    other_ws = (await create_workspace(db_session, "cv-other")).workspace.id
    received = await contract.record_inbound_message(db_session, inbound(owner_ws, uuid4()))

    assert await contract.list_recent_messages(db_session, other_ws, received.conversation_id) == []
    with pytest.raises(ConversationNotFoundError):
        await contract.record_outbound_message(
            db_session, other_ws, received.conversation_id, TextContent(text="x")
        )
    with pytest.raises(ConversationNotFoundError):
        await contract.mark_message_sent(db_session, other_ws, received.message_id, "wamid.x")


@pytest.mark.integration
async def test_failed_send_is_recorded(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "cv-failed")).workspace.id
    received = await contract.record_inbound_message(db_session, inbound(workspace_id, uuid4()))
    reply = await contract.record_outbound_message(
        db_session, workspace_id, received.conversation_id, TextContent(text="x")
    )

    failed = await contract.mark_message_failed(db_session, workspace_id, reply.id)

    assert failed.delivery_status is DeliveryStatus.FAILED
