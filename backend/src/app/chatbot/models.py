"""Tables owned by the chatbot core."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.chatbot.contract import ChatbotStatus, VersionState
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
