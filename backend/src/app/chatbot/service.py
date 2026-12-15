"""Chatbot configuration business logic: drafts, publishing, and plan limits."""

import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import (
    ChatbotInfo,
    ChatbotNotFoundError,
    ChatbotStatus,
    CreateChatbot,
    NoDraftToPublishError,
    VersionState,
)
from app.chatbot.models import Chatbot, ChatbotVersion
from app.chatbot.repository import ChatbotRepository, ChatbotVersionRepository
from app.modules.plans import contract as plans
from app.modules.workspaces import contract as workspaces
from app.shared.locks import lock_workspace_scope

CHATBOTS_LIMIT = "chatbots"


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
    workspace = await workspaces.get_workspace(session, workspace_id)
    if workspace is None:
        raise workspaces.WorkspaceNotFoundError(f"Workspace not found: {workspace_id}")

    chatbots = ChatbotRepository(session)
    versions = ChatbotVersionRepository(session)

    # Serialize creations in this workspace so two requests cannot both pass the limit.
    await lock_workspace_scope(session, workspace_id, CHATBOTS_LIMIT)
    limit = await plans.get_limit(session, workspace.plan_key, CHATBOTS_LIMIT)
    plans.check_within_limit(CHATBOTS_LIMIT, limit, await chatbots.count_not_archived(workspace_id))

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
    chatbot = await _get_locked(session, workspace_id, chatbot_id)
    versions = ChatbotVersionRepository(session)

    draft = await versions.get_in_state(workspace_id, chatbot_id, VersionState.DRAFT)
    if draft is None:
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
    else:
        draft.config = config.model_dump(mode="json")
        draft.created_by_user_id = created_by_user_id
        await session.flush()
    return await _to_info(versions, chatbot)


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
