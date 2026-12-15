"""Tables owned by the conversations module."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Identity, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.conversations.contract import (
    AuthorType,
    ConversationStatus,
    DeliveryStatus,
    Direction,
)
from app.shared.database import WorkspaceOwnedModel, created_at_column, str_enum


class Conversation(WorkspaceOwnedModel):
    """One open thread per party and channel; a closed one is never reopened."""

    __tablename__ = "conversations"
    __table_args__ = (
        Index(
            "uq_conversations_one_open_per_party",
            "workspace_id",
            "channel_id",
            "external_id",
            unique=True,
            postgresql_where=text("status <> 'CLOSED'"),
        ),
    )

    chatbot_id: Mapped[UUID]  # by id: owned by the chatbot core
    channel_id: Mapped[UUID]  # by id: chatbot_channels.id
    external_id: Mapped[str]  # who is on the other side, as the channel identifies them
    contact_id: Mapped[UUID | None]  # by id: owned by the contacts module
    status: Mapped[ConversationStatus] = mapped_column(str_enum(ConversationStatus))
    assigned_user_id: Mapped[UUID | None]
    last_message_at: Mapped[datetime]
    created_at: Mapped[datetime] = created_at_column()


class Message(WorkspaceOwnedModel):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("channel_id", "provider_message_id"),)

    # Insertion order: timestamps can tie within one transaction.
    position: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    channel_id: Mapped[UUID]  # copied from the conversation for the idempotency constraint
    direction: Mapped[Direction] = mapped_column(str_enum(Direction))
    author_type: Mapped[AuthorType] = mapped_column(str_enum(AuthorType))
    content: Mapped[dict[str, Any]]
    provider_message_id: Mapped[str | None]
    delivery_status: Mapped[DeliveryStatus | None] = mapped_column(str_enum(DeliveryStatus))
    created_at: Mapped[datetime] = created_at_column()
