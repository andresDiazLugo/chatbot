"""Incoming messages, from any channel, into stored conversations and replies.

Two steps, so a webhook can acknowledge quickly:

1. ``receive``: resolve the channel, find or create the contact, store the message.
   The caller commits.
2. ``deliver_reply``: ask the responder, store the reply, send it, record the outcome.
   Every reply attempt is an execution, with its route, usage, and events.
"""

import asyncio
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.contract import ChannelType
from app.chatbot.outbound import MessageSender, MessageSendError
from app.chatbot.responder import Reply, ReplyContext, Responder
from app.modules.contacts import contract as contacts
from app.modules.conversations import contract as conversations
from app.modules.executions import contract as executions
from app.modules.executions.contract import ExecutionStatus, FinishExecution
from app.shared.contracts import Contract

# How each channel vouches for the sender's identity.
_CONTACT_CHANNELS = {
    ChannelType.WHATSAPP: (
        contacts.ContactChannel.WHATSAPP,
        contacts.IdentityLevel.VERIFIED,  # WhatsApp delivers the sender's phone number
        contacts.VerificationMethod.CHANNEL,
    ),
    ChannelType.WEB_WIDGET: (
        contacts.ContactChannel.WEB_WIDGET,
        contacts.IdentityLevel.ANONYMOUS,  # a visitor token proves continuity, not who they are
        None,
    ),
}

FALLBACK_TEXT = "Sorry, I couldn't answer right now. Please try again in a moment."


class InboundMessage(Contract):
    channel_type: ChannelType
    account_id: str  # our account on the channel, e.g. the WhatsApp phone number id
    sender_id: str
    sender_name: str
    provider_message_id: str
    text: str
    page_context: str | None = None  # what the visitor is looking at, from the channel


class PendingReply(Contract):
    workspace_id: UUID
    chatbot_id: UUID
    conversation_id: UUID
    message_id: UUID  # the received message this reply answers
    channel: ChannelType
    channel_account_id: str
    recipient_id: str
    contact: contacts.ContactInfo
    text: str
    page_context: str | None = None


async def receive(session: AsyncSession, message: InboundMessage) -> PendingReply | None:
    """Store the message. ``None`` means nothing to answer: unknown channel or duplicate."""
    channel = await chatbots.resolve_channel(session, message.channel_type, message.account_id)
    if channel is None:
        return None

    contact_channel, level, method = _CONTACT_CHANNELS[message.channel_type]
    contact = await contacts.find_or_create_contact(
        session,
        channel.workspace_id,
        contacts.FindOrCreateContact(
            channel=contact_channel,
            external_id=message.sender_id,
            identity_level=level,
            verification_method=method,
            display_name=message.sender_name[:120],
        ),
    )
    stored = await conversations.record_inbound_message(
        session,
        conversations.RecordInboundMessage(
            workspace_id=channel.workspace_id,
            chatbot_id=channel.chatbot_id,
            channel_id=channel.channel_id,
            party_external_id=message.sender_id,
            contact_id=contact.id,
            provider_message_id=message.provider_message_id,
            content=conversations.TextContent(text=message.text[:4096]),
        ),
    )
    if stored.duplicate:
        return None
    return PendingReply(
        workspace_id=channel.workspace_id,
        chatbot_id=channel.chatbot_id,
        conversation_id=stored.conversation_id,
        message_id=stored.message_id,
        channel=message.channel_type,
        channel_account_id=message.account_id,
        recipient_id=message.sender_id,
        contact=contact,
        text=message.text,
        page_context=message.page_context,
    )


async def deliver_reply(
    session: AsyncSession, pending: PendingReply, responder: Responder, sender: MessageSender
) -> conversations.MessageInfo | None:
    """Reply to a received message, traced as an execution.

    Commits before sending, so every attempt is on record. A responder or send failure
    finishes the execution as ``FAILED`` and is raised (a failed send also marks the
    reply ``FAILED``).
    """
    workspace_id = pending.workspace_id
    execution_id = await executions.start_execution(
        session, workspace_id, pending.conversation_id, pending.message_id
    )
    await session.commit()

    reply = await ask_responder(session, responder, _reply_context(pending, execution_id))

    outcome = ExecutionStatus.FAILED if reply.failed else ExecutionStatus.SUCCEEDED
    if reply.text is None:
        await finish_reply(session, workspace_id, execution_id, outcome, reply)
        return None

    message = await conversations.record_outbound_message(
        session, workspace_id, pending.conversation_id, conversations.TextContent(text=reply.text)
    )
    await session.commit()
    try:
        provider_id = await sender.send_text(
            pending.channel_account_id, pending.recipient_id, reply.text
        )
    except MessageSendError as error:
        await conversations.mark_message_failed(session, workspace_id, message.id)
        await executions.record_event(
            session,
            workspace_id,
            execution_id,
            "message.send_failed",
            {"message_id": str(message.id), "error_code": error.code},
        )
        await finish_reply(session, workspace_id, execution_id, ExecutionStatus.FAILED, reply)
        raise

    sent = await conversations.mark_message_sent(session, workspace_id, message.id, provider_id)
    await executions.record_event(
        session, workspace_id, execution_id, "message.sent", {"message_id": str(message.id)}
    )
    await finish_reply(session, workspace_id, execution_id, outcome, reply)
    return sent


def _reply_context(pending: PendingReply, execution_id: UUID) -> ReplyContext:
    return ReplyContext(
        workspace_id=pending.workspace_id,
        chatbot_id=pending.chatbot_id,
        conversation_id=pending.conversation_id,
        contact_id=pending.contact.id,
        execution_id=execution_id,
        channel=pending.channel,
        identity_level=pending.contact.identity_level,
        text=pending.text,
        page_context=pending.page_context,
    )


class _Timeboxed:
    """Gives up on a slow responder, so a visitor waiting on a response is never left hanging."""

    def __init__(self, responder: Responder, timeout_seconds: float) -> None:
        self._responder = responder
        self._timeout = timeout_seconds

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        return await asyncio.wait_for(self._responder.respond(session, context), self._timeout)


async def reply_inline(
    session: AsyncSession, pending: PendingReply, responder: Responder, *, timeout_seconds: float
) -> conversations.MessageInfo | None:
    """Answer a received message for a caller that waits on its own HTTP response.

    Nothing is sent: the response is the delivery, so the reply is stored as ``SENT``. A
    responder failure or timeout finishes the execution as ``FAILED`` and the visitor gets
    ``FALLBACK_TEXT``. ``None`` means the responder chose to send nothing.
    """
    workspace_id = pending.workspace_id
    execution_id = await executions.start_execution(
        session, workspace_id, pending.conversation_id, pending.message_id
    )
    await session.commit()

    try:
        reply = await ask_responder(
            session, _Timeboxed(responder, timeout_seconds), _reply_context(pending, execution_id)
        )
    except Exception:
        # ask_responder recorded the failure and finished the execution.
        return await _store_sent(session, pending, FALLBACK_TEXT)

    outcome = ExecutionStatus.FAILED if reply.failed else ExecutionStatus.SUCCEEDED
    message = None if reply.text is None else await _store_sent(session, pending, reply.text)
    await finish_reply(session, workspace_id, execution_id, outcome, reply)
    return message


async def _store_sent(
    session: AsyncSession, pending: PendingReply, text: str
) -> conversations.MessageInfo:
    stored = await conversations.record_outbound_message(
        session, pending.workspace_id, pending.conversation_id, conversations.TextContent(text=text)
    )
    sent = await conversations.mark_message_sent(
        session, pending.workspace_id, stored.id, f"web:{stored.id}"
    )
    await session.commit()
    return sent


async def ask_responder(
    session: AsyncSession, responder: Responder, context: ReplyContext
) -> Reply:
    """Ask the responder. On failure, record ``responder.failed`` (error type only),
    finish the execution as ``FAILED``, and raise. Shared by every channel."""
    try:
        return await responder.respond(session, context)
    except Exception as error:
        await session.rollback()
        await executions.record_event(
            session,
            context.workspace_id,
            context.execution_id,
            "responder.failed",
            {"error_type": type(error).__name__},
        )
        await finish_reply(
            session, context.workspace_id, context.execution_id, ExecutionStatus.FAILED, None
        )
        raise


async def finish_reply(
    session: AsyncSession,
    workspace_id: UUID,
    execution_id: UUID,
    status: ExecutionStatus,
    reply: Reply | None,
) -> None:
    finish = (
        FinishExecution(status=status)
        if reply is None
        else FinishExecution(
            status=status,
            route=reply.route,
            model=reply.model,
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
            cost_micro_usd=reply.cost_micro_usd,
        )
    )
    await executions.finish_execution(session, workspace_id, execution_id, finish)
    await session.commit()
