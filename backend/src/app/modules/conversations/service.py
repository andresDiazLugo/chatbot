"""Conversations business logic."""

import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.conversations.contract import (
    AuthorType,
    ConversationNotFoundError,
    ConversationStatus,
    DeliveryStatus,
    Direction,
    InboundResult,
    MessageInfo,
    RecordInboundMessage,
    ReplyLookup,
    TextContent,
)
from app.modules.conversations.models import Conversation, Message
from app.shared.repository import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    model = Conversation

    async def find_open(
        self, workspace_id: UUID, channel_id: UUID, external_id: str
    ) -> Conversation | None:
        return await self.session.scalar(
            select(Conversation).where(
                Conversation.workspace_id == workspace_id,
                Conversation.channel_id == channel_id,
                Conversation.external_id == external_id,
                Conversation.status != ConversationStatus.CLOSED,
            )
        )


class MessageRepository(BaseRepository[Message]):
    model = Message

    async def find_by_provider_id(
        self, workspace_id: UUID, channel_id: UUID, provider_message_id: str
    ) -> Message | None:
        return await self.session.scalar(
            select(Message).where(
                Message.workspace_id == workspace_id,
                Message.channel_id == channel_id,
                Message.provider_message_id == provider_message_id,
            )
        )

    async def latest(self, workspace_id: UUID, conversation_id: UUID, limit: int) -> list[Message]:
        rows = await self.session.scalars(
            select(Message)
            .where(Message.workspace_id == workspace_id, Message.conversation_id == conversation_id)
            .order_by(Message.position.desc())
            .limit(limit)
        )
        return list(reversed(rows.all()))


async def record_inbound_message(
    session: AsyncSession, data: RecordInboundMessage
) -> InboundResult:
    messages = MessageRepository(session)

    existing = await messages.find_by_provider_id(
        data.workspace_id, data.channel_id, data.provider_message_id
    )
    if existing is not None:
        return _duplicate(existing)

    conversation = await _open_conversation(session, data)
    now = datetime.now(UTC)
    message = Message(
        workspace_id=data.workspace_id,
        conversation_id=conversation.id,
        channel_id=data.channel_id,
        direction=Direction.INBOUND,
        author_type=AuthorType.PARTY,
        content=data.content.model_dump(mode="json"),
        provider_message_id=data.provider_message_id,
    )
    try:
        async with session.begin_nested():  # a concurrent retry hits the constraint
            await messages.add(message)
    except IntegrityError:
        existing = await messages.find_by_provider_id(
            data.workspace_id, data.channel_id, data.provider_message_id
        )
        if existing is None:
            raise
        return _duplicate(existing)

    conversation.last_message_at = now
    await session.flush()
    return InboundResult(conversation_id=conversation.id, message_id=message.id, duplicate=False)


async def record_outbound_message(
    session: AsyncSession,
    workspace_id: UUID,
    conversation_id: UUID,
    content: TextContent,
    author_type: AuthorType,
) -> MessageInfo:
    conversation = await ConversationRepository(session).get(workspace_id, conversation_id)
    if conversation is None:
        raise ConversationNotFoundError(f"Conversation not found: {conversation_id}")

    message = await MessageRepository(session).add(
        Message(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            channel_id=conversation.channel_id,
            direction=Direction.OUTBOUND,
            author_type=author_type,
            content=content.model_dump(mode="json"),
            delivery_status=DeliveryStatus.PENDING,
        )
    )
    conversation.last_message_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(message)  # load the server-side created_at
    return _to_info(message)


async def mark_message_sent(
    session: AsyncSession, workspace_id: UUID, message_id: UUID, provider_message_id: str
) -> MessageInfo:
    message = await _get_outbound(session, workspace_id, message_id)
    message.provider_message_id = provider_message_id
    message.delivery_status = DeliveryStatus.SENT
    await session.flush()
    return _to_info(message)


async def mark_message_failed(
    session: AsyncSession, workspace_id: UUID, message_id: UUID
) -> MessageInfo:
    message = await _get_outbound(session, workspace_id, message_id)
    message.delivery_status = DeliveryStatus.FAILED
    await session.flush()
    return _to_info(message)


async def _get_outbound(session: AsyncSession, workspace_id: UUID, message_id: UUID) -> Message:
    message = await MessageRepository(session).get(workspace_id, message_id)
    if message is None or message.direction is not Direction.OUTBOUND:
        raise ConversationNotFoundError(f"Outbound message not found: {message_id}")
    return message


async def find_open_conversation(
    session: AsyncSession, workspace_id: UUID, channel_id: UUID, party_external_id: str
) -> UUID | None:
    conversation = await ConversationRepository(session).find_open(
        workspace_id, channel_id, party_external_id
    )
    return None if conversation is None else conversation.id


async def find_reply_to(
    session: AsyncSession, workspace_id: UUID, channel_id: UUID, provider_message_id: str
) -> ReplyLookup:
    received = await MessageRepository(session).find_by_provider_id(
        workspace_id, channel_id, provider_message_id
    )
    if received is None:
        return ReplyLookup(found=False)
    reply = await session.scalar(
        select(Message)
        .where(
            Message.workspace_id == workspace_id,
            Message.conversation_id == received.conversation_id,
            Message.direction == Direction.OUTBOUND,
            Message.position > received.position,
        )
        .order_by(Message.position)
        .limit(1)
    )
    return ReplyLookup(found=True, reply=None if reply is None else _to_info(reply))


async def list_recent_messages(
    session: AsyncSession, workspace_id: UUID, conversation_id: UUID, limit: int
) -> list[MessageInfo]:
    rows = await MessageRepository(session).latest(workspace_id, conversation_id, limit)
    return [_to_info(row) for row in rows]


async def _open_conversation(session: AsyncSession, data: RecordInboundMessage) -> Conversation:
    conversations = ConversationRepository(session)
    conversation = await conversations.find_open(
        data.workspace_id, data.channel_id, data.party_external_id
    )
    if conversation is not None:
        return conversation
    try:
        async with session.begin_nested():  # two first messages at once hit the constraint
            return await conversations.add(
                Conversation(
                    workspace_id=data.workspace_id,
                    chatbot_id=data.chatbot_id,
                    channel_id=data.channel_id,
                    external_id=data.party_external_id,
                    contact_id=data.contact_id,
                    status=ConversationStatus.ACTIVE,
                    last_message_at=datetime.now(UTC),
                )
            )
    except IntegrityError:
        conversation = await conversations.find_open(
            data.workspace_id, data.channel_id, data.party_external_id
        )
        if conversation is None:
            raise
        return conversation


def _duplicate(message: Message) -> InboundResult:
    return InboundResult(
        conversation_id=message.conversation_id, message_id=message.id, duplicate=True
    )


def _to_info(message: Message) -> MessageInfo:
    return MessageInfo(
        id=message.id,
        conversation_id=message.conversation_id,
        direction=message.direction,
        author_type=message.author_type,
        # JSON mode: strict Python mode would reject the stored literal as plain data.
        content=TextContent.model_validate_json(json.dumps(message.content)),
        delivery_status=message.delivery_status,
        created_at=message.created_at,
    )
