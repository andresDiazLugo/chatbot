"""Public contract of the chatbot core: chatbots, their versions, and their channels.

A chatbot is edited as a draft and published as a version; conversations always run
against the published version. The functions delegate to ``service``; it is imported
inside each function because ``service`` itself uses the types defined here.
"""

from datetime import datetime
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
    RETIRED = "RETIRED"  # history: a replaced draft or a previously published version


MAX_VERSIONS_PER_CHATBOT = 10  # older RETIRED versions are deleted first


class ChannelType(StrEnum):
    API = "API"
    WHATSAPP = "WHATSAPP"
    WEB_WIDGET = "WEB_WIDGET"


class ChannelStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"


class ChannelNotFoundError(AppError):
    code = "channel_not_found"


class ChannelAlreadyRegisteredError(AppError):
    code = "channel_already_registered"


class ChatbotNotFoundError(AppError):
    code = "chatbot_not_found"


class NoDraftToPublishError(AppError):
    code = "chatbot_no_draft"


class UnknownToolsError(AppError):
    code = "chatbot_unknown_tools"


class ChatbotVersionNotFoundError(AppError):
    code = "chatbot_version_not_found"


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


class VersionInfo(Contract):
    version_number: int
    state: VersionState
    config: ChatbotConfig
    created_by_user_id: UUID | None
    created_at: datetime
    published_at: datetime | None


class AddWhatsAppChannel(Contract):
    """A WhatsApp Cloud API phone number, as Meta identifies it in webhooks."""

    phone_number_id: str = Field(pattern=r"^[0-9]{1,32}$")
    display_phone_number: str = Field(min_length=1, max_length=32)
    business_account_id: str = Field(pattern=r"^[0-9]{1,32}$")


class ChannelInfo(Contract):
    id: UUID
    workspace_id: UUID
    chatbot_id: UUID
    type: ChannelType
    external_account_id: str | None
    status: ChannelStatus


class ResolvedChannel(Contract):
    """Where an incoming message belongs. Everything after resolution is scoped to it."""

    channel_id: UUID
    chatbot_id: UUID
    workspace_id: UUID


async def create_chatbot(
    session: AsyncSession,
    workspace_id: UUID,
    data: CreateChatbot,
    created_by_user_id: UUID | None = None,
) -> ChatbotInfo:
    """Create the chatbot with its first draft.

    Raises ``UnknownToolsError`` or ``PlanLimitExceededError``.
    """
    from app.chatbot import service

    return await service.create_chatbot(session, workspace_id, data, created_by_user_id)


async def save_draft(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    config: ChatbotConfig,
    created_by_user_id: UUID | None = None,
) -> ChatbotInfo:
    """Save a new draft version. The previous draft, if any, is kept as history."""
    from app.chatbot import service

    return await service.save_draft(session, workspace_id, chatbot_id, config, created_by_user_id)


async def list_versions(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> list[VersionInfo]:
    """The chatbot's kept versions, newest first. Raises ``ChatbotNotFoundError``."""
    from app.chatbot import service

    return await service.list_versions(session, workspace_id, chatbot_id)


async def restore_version(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    version_number: int,
    created_by_user_id: UUID | None = None,
) -> ChatbotInfo:
    """Copy an old version's configuration into a new draft; publish it to use it.

    Raises ``ChatbotNotFoundError``, ``ChatbotVersionNotFoundError`` or ``UnknownToolsError``.
    """
    from app.chatbot import service

    return await service.restore_version(
        session, workspace_id, chatbot_id, version_number, created_by_user_id
    )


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


async def add_whatsapp_channel(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, data: AddWhatsAppChannel
) -> ChannelInfo:
    """Raises ``ChatbotNotFoundError``, ``ChannelAlreadyRegisteredError``, or
    ``PlanLimitExceededError``."""
    from app.chatbot import service

    return await service.add_whatsapp_channel(session, workspace_id, chatbot_id, data)


async def disable_channel(
    session: AsyncSession, workspace_id: UUID, channel_id: UUID
) -> ChannelInfo:
    from app.chatbot import service

    return await service.disable_channel(session, workspace_id, channel_id)


async def resolve_channel(
    session: AsyncSession, channel_type: ChannelType, external_account_id: str
) -> ResolvedChannel | None:
    """Find the active channel an incoming message was sent to, or ``None``.

    The only lookup that is not scoped to a workspace: it is how the workspace of an
    incoming message is found. Unknown and disabled channels both return ``None``.
    """
    from app.chatbot import service

    return await service.resolve_channel(session, channel_type, external_account_id)
