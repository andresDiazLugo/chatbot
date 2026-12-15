from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import (
    MAX_VERSIONS_PER_CHATBOT,
    ChatbotNotFoundError,
    ChatbotVersionNotFoundError,
    CreateChatbot,
    VersionState,
)
from tests.factories import create_workspace

pytestmark = pytest.mark.integration


def config(instructions: str) -> ChatbotConfig:
    return ChatbotConfig(instructions=instructions)


async def history(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> list[tuple[int, VersionState, str]]:
    versions = await contract.list_versions(session, workspace_id, chatbot_id)
    return [(v.version_number, v.state, v.config.instructions) for v in versions]


async def test_every_save_keeps_the_previous_version_as_a_backup(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ver-backup")).workspace.id
    chatbot = await contract.create_chatbot(
        db_session, workspace_id, CreateChatbot(name="Bot", config=config("Original"))
    )

    await contract.save_draft(db_session, workspace_id, chatbot.id, config("Edited"))
    await contract.publish_draft(db_session, workspace_id, chatbot.id)
    await contract.save_draft(db_session, workspace_id, chatbot.id, config("Next"))

    assert await history(db_session, workspace_id, chatbot.id) == [
        (3, VersionState.DRAFT, "Next"),
        (2, VersionState.PUBLISHED, "Edited"),
        (1, VersionState.RETIRED, "Original"),
    ]


async def test_only_the_latest_versions_are_kept(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ver-limit")).workspace.id
    chatbot = await contract.create_chatbot(
        db_session, workspace_id, CreateChatbot(name="Bot", config=config("v1"))
    )
    await contract.publish_draft(db_session, workspace_id, chatbot.id)

    for number in range(2, 14):
        await contract.save_draft(db_session, workspace_id, chatbot.id, config(f"v{number}"))

    kept = await history(db_session, workspace_id, chatbot.id)
    assert MAX_VERSIONS_PER_CHATBOT == 10
    assert [number for number, _, _ in kept] == [13, 12, 11, 10, 9, 8, 7, 6, 5, 1]
    assert kept[0][1] is VersionState.DRAFT
    assert kept[-1] == (1, VersionState.PUBLISHED, "v1")  # the published version is never pruned


async def test_an_old_version_can_be_restored_and_published(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ver-restore")).workspace.id
    chatbot = await contract.create_chatbot(
        db_session, workspace_id, CreateChatbot(name="Bot", config=config("Good"))
    )
    await contract.publish_draft(db_session, workspace_id, chatbot.id)
    await contract.save_draft(db_session, workspace_id, chatbot.id, config("Bad"))
    await contract.publish_draft(db_session, workspace_id, chatbot.id)

    restored = await contract.restore_version(db_session, workspace_id, chatbot.id, 1)
    await contract.publish_draft(db_session, workspace_id, chatbot.id)

    assert restored.draft_version == 3
    assert await contract.get_published_config(db_session, workspace_id, chatbot.id) == config(
        "Good"
    )
    assert (await history(db_session, workspace_id, chatbot.id))[0] == (
        3,
        VersionState.PUBLISHED,
        "Good",
    )


async def test_restoring_a_missing_version_fails(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ver-missing")).workspace.id
    chatbot = await contract.create_chatbot(
        db_session, workspace_id, CreateChatbot(name="Bot", config=config("x"))
    )

    with pytest.raises(ChatbotVersionNotFoundError):
        await contract.restore_version(db_session, workspace_id, chatbot.id, 7)


async def test_versions_of_another_workspace_are_not_reachable(db_session: AsyncSession) -> None:
    owner_id = (await create_workspace(db_session, "ver-owner")).workspace.id
    other_id = (await create_workspace(db_session, "ver-other")).workspace.id
    chatbot = await contract.create_chatbot(
        db_session, owner_id, CreateChatbot(name="Bot", config=config("Secret"))
    )

    with pytest.raises(ChatbotNotFoundError):
        await contract.list_versions(db_session, other_id, chatbot.id)
    with pytest.raises(ChatbotNotFoundError):
        await contract.restore_version(db_session, other_id, chatbot.id, 1)
