"""Public contract of the chatbot core: create, edit, publish, and read chatbots.

A chatbot is edited as a draft and published as a version; conversations always run
against the published version. The functions delegate to ``service``; it is imported
inside each function because ``service`` itself uses the types defined here.
"""

from enum import StrEnum
from uuid import UUID

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.config import ChatbotConfig
from app.shared.contracts import Contract
from app.shared.errors import AppError


class ChatbotStatus(StrEnum):
    DRAFT = "DRAFT"  # never published
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ARCHIVED = "ARCHIVED"


class VersionState(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    RETIRED = "RETIRED"


class ChatbotNotFoundError(AppError):
    code = "chatbot_not_found"


class NoDraftToPublishError(AppError):
    code = "chatbot_no_draft"


class CreateChatbot(Contract):
    name: str = Field(min_length=1, max_length=120)
    config: ChatbotConfig


class ChatbotInfo(Contract):
    id: UUID
    workspace_id: UUID
    name: str
    status: ChatbotStatus
    published_version: int | None
    draft_version: int | None


async def create_chatbot(
    session: AsyncSession,
    workspace_id: UUID,
    data: CreateChatbot,
    created_by_user_id: UUID | None = None,
) -> ChatbotInfo:
    """Create the chatbot with its first draft. Raises ``PlanLimitExceededError``."""
    from app.chatbot import service

    return await service.create_chatbot(session, workspace_id, data, created_by_user_id)


async def save_draft(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    config: ChatbotConfig,
    created_by_user_id: UUID | None = None,
) -> ChatbotInfo:
    """Replace the draft's configuration, or start a new draft after a publish."""
    from app.chatbot import service

    return await service.save_draft(session, workspace_id, chatbot_id, config, created_by_user_id)


async def publish_draft(session: AsyncSession, workspace_id: UUID, chatbot_id: UUID) -> ChatbotInfo:
    """Publish the draft; the previously published version is retired."""
    from app.chatbot import service

    return await service.publish_draft(session, workspace_id, chatbot_id)


async def get_chatbot(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> ChatbotInfo | None:
    from app.chatbot import service

    return await service.get_chatbot(session, workspace_id, chatbot_id)


async def get_published_config(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> ChatbotConfig | None:
    """The configuration conversations must use, or ``None`` if never published."""
    from app.chatbot import service

    return await service.get_published_config(session, workspace_id, chatbot_id)
