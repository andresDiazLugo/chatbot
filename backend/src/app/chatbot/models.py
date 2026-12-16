"""Tables owned by the chatbot core."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.chatbot.contract import ChannelStatus, ChannelType, ChatbotStatus, VersionState
from app.shared.database import WorkspaceOwnedModel, created_at_column, str_enum


class Chatbot(WorkspaceOwnedModel):
    __tablename__ = "chatbots"

    name: Mapped[str]
    status: Mapped[ChatbotStatus] = mapped_column(str_enum(ChatbotStatus))
    published_version_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = created_at_column()


class ChatbotVersion(WorkspaceOwnedModel):
    """One configuration of a chatbot. At most one DRAFT and one PUBLISHED per chatbot."""

    __tablename__ = "chatbot_versions"
    __table_args__ = (
        UniqueConstraint("chatbot_id", "version_number"),
        Index(
            "uq_chatbot_versions_one_published",
            "chatbot_id",
            unique=True,
            postgresql_where=text("state = 'PUBLISHED'"),
        ),
        Index(
            "uq_chatbot_versions_one_draft",
            "chatbot_id",
            unique=True,
            postgresql_where=text("state = 'DRAFT'"),
        ),
    )

    chatbot_id: Mapped[UUID] = mapped_column(ForeignKey("chatbots.id", ondelete="CASCADE"))
    version_number: Mapped[int]
    config: Mapped[dict[str, Any]]
    state: Mapped[VersionState] = mapped_column(str_enum(VersionState))
    created_by_user_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = created_at_column()
    published_at: Mapped[datetime | None]


class ChatbotChannel(WorkspaceOwnedModel):
    """Where a chatbot is published. Incoming messages resolve channel -> chatbot -> workspace.

    A web widget channel also has a public key (not a secret) and the origins allowed to
    embed it.
    """

    __tablename__ = "chatbot_channels"
    __table_args__ = (UniqueConstraint("type", "external_account_id"),)

    chatbot_id: Mapped[UUID] = mapped_column(ForeignKey("chatbots.id", ondelete="CASCADE"))
    type: Mapped[ChannelType] = mapped_column(str_enum(ChannelType))
    external_account_id: Mapped[str | None]
    settings: Mapped[dict[str, Any]]
    secret_id: Mapped[UUID | None]  # provider token, by reference (SecretVault, later)
    public_key: Mapped[str | None] = mapped_column(unique=True)  # web widget only
    allowed_origins: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    status: Mapped[ChannelStatus] = mapped_column(str_enum(ChannelStatus))
    created_at: Mapped[datetime] = created_at_column()


class WidgetPageRule(WorkspaceOwnedModel):
    """A web widget rule for the pages whose path matches ``url_pattern``.

    The first rule by ``position`` that matches wins. ``context`` stays on the server: it
    is given to the chatbot as reference data and never sent to the browser.
    """

    __tablename__ = "widget_page_rules"
    __table_args__ = (UniqueConstraint("channel_id", "position"),)

    channel_id: Mapped[UUID] = mapped_column(
        ForeignKey("chatbot_channels.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    name: Mapped[str]
    url_pattern: Mapped[str]
    enabled: Mapped[bool] = mapped_column(default=True)
    triggers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    greeting: Mapped[str | None]
    suggested_questions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    context: Mapped[str] = mapped_column(default="")
    context_source: Mapped[str] = mapped_column(default="MANUAL")  # MANUAL now, ANALYZED later
    created_at: Mapped[datetime] = created_at_column()
