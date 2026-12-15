"""Incoming messages, from any channel, into stored conversations and replies.

Two steps, so a webhook can acknowledge quickly:

1. ``receive``: resolve the channel, find or create the contact, store the message.
   The caller commits.
2. ``deliver_reply``: ask the responder, store the reply, send it, record the outcome.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.contract import ChannelType
from app.chatbot.outbound import MessageSender, MessageSendError
from app.chatbot.responder import ReplyContext, Responder
from app.modules.contacts import contract as contacts
from app.modules.conversations import contract as conversations
from app.shared.contracts import Contract

# How each channel vouches for the sender's identity.
_CONTACT_CHANNELS = {
    ChannelType.WHATSAPP: (
        contacts.ContactChannel.WHATSAPP,
        contacts.IdentityLevel.VERIFIED,  # WhatsApp delivers the sender's phone number
        contacts.VerificationMethod.CHANNEL,
    ),
}


class InboundMessage(Contract):
    channel_type: ChannelType
    account_id: str  # our account on the channel, e.g. the WhatsApp phone number id
    sender_id: str
    sender_name: str
    provider_message_id: str
    text: str


class PendingReply(Contract):
    workspace_id: UUID
    chatbot_id: UUID
    conversation_id: UUID
    channel_account_id: str
    recipient_id: str
    contact: contacts.ContactInfo
    text: str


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
        channel_account_id=message.account_id,
        recipient_id=message.sender_id,
        contact=contact,
        text=message.text,
    )


async def deliver_reply(
    session: AsyncSession, pending: PendingReply, responder: Responder, sender: MessageSender
) -> conversations.MessageInfo | None:
    """Reply to a received message. Commits before sending, so every attempt is on record.

    Raises ``MessageSendError`` after recording the reply as ``FAILED``.
    """
    text = await responder.respond(
        session,
        ReplyContext(
            workspace_id=pending.workspace_id,
            chatbot_id=pending.chatbot_id,
            conversation_id=pending.conversation_id,
            contact_id=pending.contact.id,
            text=pending.text,
        ),
    )
    if text is None:
        return None

    reply = await conversations.record_outbound_message(
        session, pending.workspace_id, pending.conversation_id, conversations.TextContent(text=text)
    )
    await session.commit()
    try:
        provider_id = await sender.send_text(pending.channel_account_id, pending.recipient_id, text)
    except MessageSendError:
        await conversations.mark_message_failed(session, pending.workspace_id, reply.id)
        await session.commit()
        raise
    sent = await conversations.mark_message_sent(
        session, pending.workspace_id, reply.id, provider_id
    )
    await session.commit()
    return sent
