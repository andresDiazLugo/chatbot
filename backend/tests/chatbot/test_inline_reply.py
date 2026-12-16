"""``reply_inline``: answer inside the caller's own HTTP response (the web widget)."""

import asyncio
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot import intake
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import AddWebChannel, ChannelType, CreateChatbot
from app.chatbot.intake import FALLBACK_TEXT, InboundMessage, PendingReply
from app.chatbot.responder import Reply, ReplyContext
from app.chatbot.router import DeterministicResponder
from app.modules.contacts.contract import IdentityLevel
from app.modules.conversations import contract as conversations
from app.modules.conversations.contract import DeliveryStatus, Direction
from app.modules.executions import contract as executions
from app.modules.executions.contract import ExecutionRoute, ExecutionStatus
from tests.factories import create_workspace

pytestmark = pytest.mark.integration
KEY_ORIGIN = "https://shop.example.com"


class Echo:
    def __init__(self, text: str = "Cortamos pelo.") -> None:
        self.text = text
        self.contexts: list[ReplyContext] = []

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        self.contexts.append(context)
        return Reply(text=self.text, route=ExecutionRoute.GRAPH, model="m")


class Slow:
    def __init__(self) -> None:
        self.contexts: list[ReplyContext] = []

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        self.contexts.append(context)
        await asyncio.sleep(2)
        return Reply(text="late", route=ExecutionRoute.GRAPH)


class Boom:
    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        raise AssertionError("the model must not be called")


async def pending(
    session: AsyncSession, slug: str, text: str = "qué hacen?", page: str | None = "Haircuts."
) -> tuple[UUID, PendingReply]:
    workspace_id = (await create_workspace(session, slug)).workspace.id
    chatbot = await chatbots.create_chatbot(
        session,
        workspace_id,
        CreateChatbot(name="Bot", config=ChatbotConfig(instructions="Help customers.")),
    )
    channel = await chatbots.add_web_channel(
        session, workspace_id, chatbot.id, AddWebChannel(allowed_origins=(KEY_ORIGIN,))
    )
    received = await intake.receive(
        session,
        InboundMessage(
            channel_type=ChannelType.WEB_WIDGET,
            account_id=channel.public_key,
            sender_id="visitor-hash-1",
            sender_name="Visitor",
            provider_message_id="client-1",
            text=text,
            page_context=page,
        ),
    )
    assert received is not None
    return workspace_id, received


async def test_web_visitor_is_an_anonymous_contact(db_session: AsyncSession) -> None:
    _, received = await pending(db_session, "ir-contact")
    assert received.contact.identity_level is IdentityLevel.ANONYMOUS
    assert received.page_context == "Haircuts."


async def test_reply_inline_stores_reply_as_sent_and_passes_page_context(
    db_session: AsyncSession,
) -> None:
    workspace_id, received = await pending(db_session, "ir-ok")
    responder = Echo()

    message = await intake.reply_inline(db_session, received, responder, timeout_seconds=5)

    assert message is not None
    assert message.content.text == "Cortamos pelo."
    assert message.direction is Direction.OUTBOUND
    assert message.delivery_status is DeliveryStatus.SENT
    assert responder.contexts[0].page_context == "Haircuts."
    assert responder.contexts[0].channel is ChannelType.WEB_WIDGET
    assert responder.contexts[0].identity_level is IdentityLevel.ANONYMOUS
    execution = await executions.get_execution(
        db_session, workspace_id, responder.contexts[0].execution_id
    )
    assert execution is not None
    assert execution.status is ExecutionStatus.SUCCEEDED


async def test_reply_inline_greeting_uses_router_without_model(db_session: AsyncSession) -> None:
    _, received = await pending(db_session, "ir-greet", text="hola")

    message = await intake.reply_inline(
        db_session, received, DeterministicResponder(fallback=Boom()), timeout_seconds=5
    )

    assert message is not None
    assert message.content.text  # a fixed greeting, no model involved


async def test_reply_inline_timeout_returns_fixed_message_and_fails_execution(
    db_session: AsyncSession,
) -> None:
    workspace_id, received = await pending(db_session, "ir-slow")

    slow = Slow()
    message = await intake.reply_inline(db_session, received, slow, timeout_seconds=0.05)

    assert message is not None
    assert message.content.text == FALLBACK_TEXT
    assert message.delivery_status is DeliveryStatus.SENT
    history = await conversations.list_recent_messages(
        db_session, workspace_id, received.conversation_id
    )
    assert [m.direction for m in history] == [Direction.INBOUND, Direction.OUTBOUND]
    execution = await executions.get_execution(
        db_session, workspace_id, slow.contexts[0].execution_id
    )
    assert execution is not None
    assert execution.status is ExecutionStatus.FAILED
    events = await executions.list_events(db_session, workspace_id, execution.id)
    assert [e.event_type for e in events] == ["responder.failed"]
