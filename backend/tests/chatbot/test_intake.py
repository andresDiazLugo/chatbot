from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot import intake
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import AddWhatsAppChannel, ChannelType, CreateChatbot
from app.chatbot.intake import InboundMessage, PendingReply
from app.chatbot.outbound import MessageSendError
from app.chatbot.responder import ReplyContext
from app.modules.contacts.contract import IdentityLevel
from app.modules.conversations import contract as conversations
from app.modules.conversations.contract import DeliveryStatus, Direction
from tests.factories import create_workspace

pytestmark = pytest.mark.integration

PHONE_NUMBER_ID = "111222333"


class FakeSender:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.fail = fail

    async def send_text(self, account_id: str, to: str, text: str) -> str:
        if self.fail:
            raise MessageSendError("provider unavailable")
        self.sent.append((account_id, to, text))
        return f"wamid.out.{len(self.sent)}"


class FixedResponder:
    def __init__(self, text: str | None) -> None:
        self.text = text
        self.contexts: list[ReplyContext] = []

    async def respond(self, session: AsyncSession, context: ReplyContext) -> str | None:
        self.contexts.append(context)
        return self.text


async def setup_channel(session: AsyncSession, slug: str) -> UUID:
    workspace_id = (await create_workspace(session, slug)).workspace.id
    chatbot = await chatbots.create_chatbot(
        session,
        workspace_id,
        CreateChatbot(name="Bot", config=ChatbotConfig(instructions="Help customers.")),
    )
    await chatbots.add_whatsapp_channel(
        session,
        workspace_id,
        chatbot.id,
        AddWhatsAppChannel(
            phone_number_id=PHONE_NUMBER_ID,
            display_phone_number="+54 11 5555-9999",
            business_account_id="444555666",
        ),
    )
    return workspace_id


def message(provider_message_id: str = "wamid.in.1", text: str = "Hola") -> InboundMessage:
    return InboundMessage(
        channel_type=ChannelType.WHATSAPP,
        account_id=PHONE_NUMBER_ID,
        sender_id="5491155550000",
        sender_name="Juan",
        provider_message_id=provider_message_id,
        text=text,
    )


async def test_received_message_is_stored_with_a_verified_contact(
    db_session: AsyncSession,
) -> None:
    workspace_id = await setup_channel(db_session, "in-store")

    pending = await intake.receive(db_session, message())

    assert pending is not None
    assert pending.workspace_id == workspace_id
    assert pending.recipient_id == "5491155550000"
    assert pending.contact.identity_level is IdentityLevel.VERIFIED
    [stored] = await conversations.list_recent_messages(
        db_session, workspace_id, pending.conversation_id
    )
    assert stored.direction is Direction.INBOUND
    assert stored.content.text == "Hola"


async def test_duplicate_delivery_needs_no_reply(db_session: AsyncSession) -> None:
    await setup_channel(db_session, "in-dup")
    await intake.receive(db_session, message())

    assert await intake.receive(db_session, message()) is None


async def test_message_to_an_unknown_number_is_ignored(db_session: AsyncSession) -> None:
    unknown = message().model_copy(update={"account_id": "999"})

    assert await intake.receive(db_session, unknown) is None


async def received(session: AsyncSession, slug: str) -> PendingReply:
    await setup_channel(session, slug)
    pending = await intake.receive(session, message())
    assert pending is not None
    return pending


async def test_reply_is_sent_and_recorded(db_session: AsyncSession) -> None:
    pending = await received(db_session, "in-reply")
    sender, responder = FakeSender(), FixedResponder("¡Hola Juan!")

    reply = await intake.deliver_reply(db_session, pending, responder, sender)

    assert sender.sent == [(PHONE_NUMBER_ID, "5491155550000", "¡Hola Juan!")]
    assert responder.contexts[0].text == "Hola"
    assert reply is not None
    assert reply.delivery_status is DeliveryStatus.SENT
    history = await conversations.list_recent_messages(
        db_session, pending.workspace_id, pending.conversation_id
    )
    assert [m.direction for m in history] == [Direction.INBOUND, Direction.OUTBOUND]


async def test_failed_send_is_recorded_and_raised(db_session: AsyncSession) -> None:
    pending = await received(db_session, "in-fail")

    with pytest.raises(MessageSendError):
        await intake.deliver_reply(db_session, pending, FixedResponder("x"), FakeSender(fail=True))

    history = await conversations.list_recent_messages(
        db_session, pending.workspace_id, pending.conversation_id
    )
    assert history[-1].delivery_status is DeliveryStatus.FAILED


async def test_nothing_is_sent_when_the_responder_has_no_answer(
    db_session: AsyncSession,
) -> None:
    pending = await received(db_session, "in-silent")
    sender = FakeSender()

    assert await intake.deliver_reply(db_session, pending, FixedResponder(None), sender) is None
    assert sender.sent == []
