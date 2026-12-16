"""Public contract of the conversations module: what was said, on which channel, by whom.

Chatbots, channels, and contacts are referenced by id only (no cross-module foreign
keys). The functions delegate to ``service``; it is imported inside each function
because ``service`` itself uses the types defined here.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.contracts import Contract
from app.shared.errors import AppError


class ConversationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    WAITING_FOR_AGENT = "WAITING_FOR_AGENT"
    HUMAN = "HUMAN"
    CLOSED = "CLOSED"


class Direction(StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


class AuthorType(StrEnum):
    PARTY = "PARTY"  # the contact or user on the other side
    ASSISTANT = "ASSISTANT"
    MEMBER = "MEMBER"  # a workspace member answering by hand
    SYSTEM = "SYSTEM"


class DeliveryStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    DELIVERED = "DELIVERED"
    READ = "READ"
    FAILED = "FAILED"


class ConversationNotFoundError(AppError):
    code = "conversation_not_found"


class TextContent(Contract):
    """Message content. Buttons, lists, and media get their own types when needed."""

    type: Literal["text"] = "text"
    text: str = Field(min_length=1, max_length=4096)


class RecordInboundMessage(Contract):
    workspace_id: UUID
    chatbot_id: UUID
    channel_id: UUID
    party_external_id: str = Field(min_length=1, max_length=200)
    contact_id: UUID | None
    provider_message_id: str = Field(min_length=1, max_length=200)
    content: TextContent


class InboundResult(Contract):
    conversation_id: UUID
    message_id: UUID
    duplicate: bool  # the provider delivered this message before: do not answer it again


class MessageInfo(Contract):
    id: UUID
    conversation_id: UUID
    direction: Direction
    author_type: AuthorType
    content: TextContent
    delivery_status: DeliveryStatus | None
    created_at: datetime


class ReplyLookup(Contract):
    """What became of a received message: not stored, stored and unanswered, or answered."""

    found: bool
    reply: MessageInfo | None = None


async def record_inbound_message(
    session: AsyncSession, data: RecordInboundMessage
) -> InboundResult:
    """Store a received message in the party's open conversation, opening one if needed.

    Idempotent per ``(channel_id, provider_message_id)``: providers retry webhooks.
    """
    from app.modules.conversations import service

    return await service.record_inbound_message(session, data)


async def record_outbound_message(
    session: AsyncSession,
    workspace_id: UUID,
    conversation_id: UUID,
    content: TextContent,
    author_type: AuthorType = AuthorType.ASSISTANT,
) -> MessageInfo:
    """Store a reply before sending it, with delivery status ``PENDING``."""
    from app.modules.conversations import service

    return await service.record_outbound_message(
        session, workspace_id, conversation_id, content, author_type
    )


async def mark_message_sent(
    session: AsyncSession, workspace_id: UUID, message_id: UUID, provider_message_id: str
) -> MessageInfo:
    from app.modules.conversations import service

    return await service.mark_message_sent(session, workspace_id, message_id, provider_message_id)


async def list_recent_messages(
    session: AsyncSession, workspace_id: UUID, conversation_id: UUID, limit: int = 20
) -> list[MessageInfo]:
    """The latest ``limit`` messages, oldest first. Empty for another workspace's id."""
    from app.modules.conversations import service

    return await service.list_recent_messages(session, workspace_id, conversation_id, limit)


async def mark_message_failed(
    session: AsyncSession, workspace_id: UUID, message_id: UUID
) -> MessageInfo:
    from app.modules.conversations import service

    return await service.mark_message_failed(session, workspace_id, message_id)


async def find_open_conversation(
    session: AsyncSession, workspace_id: UUID, channel_id: UUID, party_external_id: str
) -> UUID | None:
    """The party's open conversation on the channel, or ``None``."""
    from app.modules.conversations import service

    return await service.find_open_conversation(
        session, workspace_id, channel_id, party_external_id
    )


async def find_reply_to(
    session: AsyncSession, workspace_id: UUID, channel_id: UUID, provider_message_id: str
) -> ReplyLookup:
    """The stored reply to a received message, found by the id the provider gave it."""
    from app.modules.conversations import service

    return await service.find_reply_to(session, workspace_id, channel_id, provider_message_id)
