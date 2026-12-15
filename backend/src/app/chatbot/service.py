"""Chatbot core business logic: drafts, publishing, channels, and plan limits."""

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import registry
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import (
    MAX_VERSIONS_PER_CHATBOT,
    AddWhatsAppChannel,
    ChannelAlreadyRegisteredError,
    ChannelInfo,
    ChannelNotFoundError,
    ChannelStatus,
    ChannelType,
    ChatbotInfo,
    ChatbotNotFoundError,
    ChatbotStatus,
    ChatbotVersionNotFoundError,
    CreateChatbot,
    NoDraftToPublishError,
    ResolvedChannel,
    UnknownToolsError,
    VersionInfo,
    VersionState,
)
from app.chatbot.models import Chatbot, ChatbotChannel, ChatbotVersion
from app.chatbot.repository import (
    ChatbotChannelRepository,
    ChatbotRepository,
    ChatbotVersionRepository,
)
from app.modules.plans import contract as plans
from app.modules.workspaces import contract as workspaces
from app.shared.locks import lock_workspace_scope

CHATBOTS_LIMIT = "chatbots"
CHANNELS_LIMIT = "channels"


async def _to_info(versions: ChatbotVersionRepository, chatbot: Chatbot) -> ChatbotInfo:
    published = await versions.get_in_state(
        chatbot.workspace_id, chatbot.id, VersionState.PUBLISHED
    )
    draft = await versions.get_in_state(chatbot.workspace_id, chatbot.id, VersionState.DRAFT)
    return ChatbotInfo(
        id=chatbot.id,
        workspace_id=chatbot.workspace_id,
        name=chatbot.name,
        status=chatbot.status,
        published_version=published.version_number if published else None,
        draft_version=draft.version_number if draft else None,
    )


async def create_chatbot(
    session: AsyncSession,
    workspace_id: UUID,
    data: CreateChatbot,
    created_by_user_id: UUID | None,
) -> ChatbotInfo:
    _check_tools_exist(data.config)
    chatbots = ChatbotRepository(session)
    versions = ChatbotVersionRepository(session)

    await _lock_and_check_limit(session, workspace_id, CHATBOTS_LIMIT, chatbots.count_not_archived)

    chatbot = await chatbots.add(
        Chatbot(workspace_id=workspace_id, name=data.name, status=ChatbotStatus.DRAFT)
    )
    await versions.add(
        ChatbotVersion(
            workspace_id=workspace_id,
            chatbot_id=chatbot.id,
            version_number=1,
            config=data.config.model_dump(mode="json"),
            state=VersionState.DRAFT,
            created_by_user_id=created_by_user_id,
        )
    )
    return await _to_info(versions, chatbot)


async def save_draft(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    config: ChatbotConfig,
    created_by_user_id: UUID | None,
) -> ChatbotInfo:
    _check_tools_exist(config)
    chatbot = await _get_locked(session, workspace_id, chatbot_id)
    versions = ChatbotVersionRepository(session)

    draft = await versions.get_in_state(workspace_id, chatbot_id, VersionState.DRAFT)
    if draft is not None:
        draft.state = VersionState.RETIRED  # kept as history
        await session.flush()  # free the one-draft slot before taking it
    await versions.add(
        ChatbotVersion(
            workspace_id=workspace_id,
            chatbot_id=chatbot_id,
            version_number=await versions.next_version_number(workspace_id, chatbot_id),
            config=config.model_dump(mode="json"),
            state=VersionState.DRAFT,
            created_by_user_id=created_by_user_id,
        )
    )
    await versions.delete_oldest_retired(workspace_id, chatbot_id, MAX_VERSIONS_PER_CHATBOT)
    return await _to_info(versions, chatbot)


async def list_versions(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> list[VersionInfo]:
    if await ChatbotRepository(session).get(workspace_id, chatbot_id) is None:
        raise ChatbotNotFoundError(f"Chatbot not found: {chatbot_id}")
    versions = await ChatbotVersionRepository(session).list_newest_first(workspace_id, chatbot_id)
    return [
        VersionInfo(
            version_number=v.version_number,
            state=v.state,
            config=ChatbotConfig.model_validate_json(json.dumps(v.config)),
            created_by_user_id=v.created_by_user_id,
            created_at=v.created_at,
            published_at=v.published_at,
        )
        for v in versions
    ]


async def restore_version(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    version_number: int,
    created_by_user_id: UUID | None,
) -> ChatbotInfo:
    await _get_locked(session, workspace_id, chatbot_id)
    old = await ChatbotVersionRepository(session).get_number(
        workspace_id, chatbot_id, version_number
    )
    if old is None:
        raise ChatbotVersionNotFoundError(f"Chatbot {chatbot_id} has no version {version_number}")
    config = ChatbotConfig.model_validate_json(json.dumps(old.config))
    return await save_draft(session, workspace_id, chatbot_id, config, created_by_user_id)


async def publish_draft(session: AsyncSession, workspace_id: UUID, chatbot_id: UUID) -> ChatbotInfo:
    chatbot = await _get_locked(session, workspace_id, chatbot_id)
    versions = ChatbotVersionRepository(session)

    draft = await versions.get_in_state(workspace_id, chatbot_id, VersionState.DRAFT)
    if draft is None:
        raise NoDraftToPublishError(f"Chatbot {chatbot_id} has no draft to publish")

    current = await versions.get_in_state(workspace_id, chatbot_id, VersionState.PUBLISHED)
    if current is not None:
        current.state = VersionState.RETIRED
        await session.flush()  # free the one-published slot before taking it

    draft.state = VersionState.PUBLISHED
    draft.published_at = datetime.now(UTC)
    chatbot.published_version_id = draft.id
    if chatbot.status is ChatbotStatus.DRAFT:
        chatbot.status = ChatbotStatus.ACTIVE
    await session.flush()
    return await _to_info(versions, chatbot)


async def get_chatbot(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> ChatbotInfo | None:
    chatbot = await ChatbotRepository(session).get(workspace_id, chatbot_id)
    if chatbot is None:
        return None
    return await _to_info(ChatbotVersionRepository(session), chatbot)


async def get_published_config(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> ChatbotConfig | None:
    published = await ChatbotVersionRepository(session).get_in_state(
        workspace_id, chatbot_id, VersionState.PUBLISHED
    )
    if published is None:
        return None
    # JSON mode: stored enum values are strings, which strict Python mode would reject.
    return ChatbotConfig.model_validate_json(json.dumps(published.config))


async def _get_locked(session: AsyncSession, workspace_id: UUID, chatbot_id: UUID) -> Chatbot:
    chatbot = await ChatbotRepository(session).get_for_update(workspace_id, chatbot_id)
    if chatbot is None:
        raise ChatbotNotFoundError(f"Chatbot not found: {chatbot_id}")
    return chatbot


async def add_whatsapp_channel(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, data: AddWhatsAppChannel
) -> ChannelInfo:
    if await ChatbotRepository(session).get(workspace_id, chatbot_id) is None:
        raise ChatbotNotFoundError(f"Chatbot not found: {chatbot_id}")

    channels = ChatbotChannelRepository(session)
    await _lock_and_check_limit(session, workspace_id, CHANNELS_LIMIT, channels.count_active)

    # Checked across workspaces: a phone number belongs to one tenant. The message does
    # not say which workspace has it.
    if await channels.find_by_account(ChannelType.WHATSAPP, data.phone_number_id) is not None:
        raise ChannelAlreadyRegisteredError(
            f"WhatsApp number {data.phone_number_id} is already registered"
        )

    channel = ChatbotChannel(
        workspace_id=workspace_id,
        chatbot_id=chatbot_id,
        type=ChannelType.WHATSAPP,
        external_account_id=data.phone_number_id,
        settings={
            "display_phone_number": data.display_phone_number,
            "business_account_id": data.business_account_id,
        },
        status=ChannelStatus.ACTIVE,
    )
    try:
        async with session.begin_nested():  # a concurrent registration hits the constraint
            await channels.add(channel)
    except IntegrityError as error:
        raise ChannelAlreadyRegisteredError(
            f"WhatsApp number {data.phone_number_id} is already registered"
        ) from error
    return _channel_info(channel)


async def disable_channel(
    session: AsyncSession, workspace_id: UUID, channel_id: UUID
) -> ChannelInfo:
    channel = await ChatbotChannelRepository(session).get(workspace_id, channel_id)
    if channel is None:
        raise ChannelNotFoundError(f"Channel not found: {channel_id}")
    channel.status = ChannelStatus.DISABLED
    await session.flush()
    return _channel_info(channel)


async def resolve_channel(
    session: AsyncSession, channel_type: ChannelType, external_account_id: str
) -> ResolvedChannel | None:
    channel = await ChatbotChannelRepository(session).find_by_account(
        channel_type, external_account_id
    )
    if channel is None or channel.status is not ChannelStatus.ACTIVE:
        return None
    return ResolvedChannel(
        channel_id=channel.id, chatbot_id=channel.chatbot_id, workspace_id=channel.workspace_id
    )


def _channel_info(channel: ChatbotChannel) -> ChannelInfo:
    return ChannelInfo(
        id=channel.id,
        workspace_id=channel.workspace_id,
        chatbot_id=channel.chatbot_id,
        type=channel.type,
        external_account_id=channel.external_account_id,
        status=channel.status,
    )


async def _lock_and_check_limit(
    session: AsyncSession,
    workspace_id: UUID,
    limit_key: str,
    count: Callable[[UUID], Awaitable[int]],
) -> None:
    """Raise if the workspace is at its plan limit for ``limit_key``.

    Holds a workspace lock until the transaction ends, so two concurrent creations
    cannot both pass the check.
    """
    workspace = await workspaces.get_workspace(session, workspace_id)
    if workspace is None:
        raise workspaces.WorkspaceNotFoundError(f"Workspace not found: {workspace_id}")
    await lock_workspace_scope(session, workspace_id, limit_key)
    limit = await plans.get_limit(session, workspace.plan_key, limit_key)
    plans.check_within_limit(limit_key, limit, await count(workspace_id))


def _check_tools_exist(config: ChatbotConfig) -> None:
    unknown = registry.get_registry().unknown_tools(config.enabled_tools)
    if unknown:
        raise UnknownToolsError(f"Unknown tools: {', '.join(unknown)}")
