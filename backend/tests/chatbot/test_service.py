from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import (
    ChatbotNotFoundError,
    ChatbotStatus,
    CreateChatbot,
    NoDraftToPublishError,
)
from app.chatbot.repository import ChatbotRepository
from app.modules.plans.contract import PlanLimitExceededError
from tests.factories import create_workspace

pytestmark = pytest.mark.integration


def config(instructions: str = "You are the assistant of a barber shop.") -> ChatbotConfig:
    return ChatbotConfig(instructions=instructions)


async def new_chatbot(session: AsyncSession, workspace_id: UUID) -> contract.ChatbotInfo:
    return await contract.create_chatbot(
        session, workspace_id, CreateChatbot(name="Front desk", config=config())
    )


async def test_new_chatbot_starts_as_draft_without_published_version(
    db_session: AsyncSession,
) -> None:
    workspace = await create_workspace(db_session, "bot-new")

    chatbot = await new_chatbot(db_session, workspace.workspace.id)

    assert chatbot.status is ChatbotStatus.DRAFT
    assert chatbot.published_version is None
    assert chatbot.draft_version == 1
    published = await contract.get_published_config(db_session, workspace.workspace.id, chatbot.id)
    assert published is None


async def test_publishing_activates_the_chatbot(db_session: AsyncSession) -> None:
    workspace = await create_workspace(db_session, "bot-publish")
    chatbot = await new_chatbot(db_session, workspace.workspace.id)

    published = await contract.publish_draft(db_session, workspace.workspace.id, chatbot.id)

    assert published.status is ChatbotStatus.ACTIVE
    assert published.published_version == 1
    assert published.draft_version is None
    active = await contract.get_published_config(db_session, workspace.workspace.id, chatbot.id)
    assert active == config()


async def test_publishing_without_a_draft_fails(db_session: AsyncSession) -> None:
    workspace = await create_workspace(db_session, "bot-nodraft")
    chatbot = await new_chatbot(db_session, workspace.workspace.id)
    await contract.publish_draft(db_session, workspace.workspace.id, chatbot.id)

    with pytest.raises(NoDraftToPublishError):
        await contract.publish_draft(db_session, workspace.workspace.id, chatbot.id)


async def test_editing_a_published_chatbot_keeps_serving_the_published_config(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "bot-edit")).workspace.id
    chatbot = await new_chatbot(db_session, workspace_id)
    await contract.publish_draft(db_session, workspace_id, chatbot.id)

    edited = await contract.save_draft(
        db_session, workspace_id, chatbot.id, config("New instructions")
    )

    assert edited.draft_version == 2
    assert edited.published_version == 1
    assert await contract.get_published_config(db_session, workspace_id, chatbot.id) == config()


async def test_saving_twice_publishes_the_latest_save(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "bot-twice")).workspace.id
    chatbot = await new_chatbot(db_session, workspace_id)

    await contract.save_draft(db_session, workspace_id, chatbot.id, config("First"))
    saved = await contract.save_draft(db_session, workspace_id, chatbot.id, config("Second"))

    assert saved.draft_version == 3  # v1 at creation, one new version per save
    await contract.publish_draft(db_session, workspace_id, chatbot.id)
    assert await contract.get_published_config(db_session, workspace_id, chatbot.id) == config(
        "Second"
    )


async def test_publishing_a_new_version_replaces_the_previous_one(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "bot-v2")).workspace.id
    chatbot = await new_chatbot(db_session, workspace_id)
    await contract.publish_draft(db_session, workspace_id, chatbot.id)
    await contract.save_draft(db_session, workspace_id, chatbot.id, config("Version two"))

    published = await contract.publish_draft(db_session, workspace_id, chatbot.id)

    assert published.published_version == 2
    assert await contract.get_published_config(db_session, workspace_id, chatbot.id) == config(
        "Version two"
    )


async def test_plan_limit_on_chatbots_is_enforced(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "bot-limit")).workspace.id
    for _ in range(3):  # free plan allows 3
        await new_chatbot(db_session, workspace_id)

    with pytest.raises(PlanLimitExceededError):
        await new_chatbot(db_session, workspace_id)


async def test_chatbot_of_another_workspace_is_not_found(db_session: AsyncSession) -> None:
    owner_id = (await create_workspace(db_session, "bot-owner")).workspace.id
    other_id = (await create_workspace(db_session, "bot-other")).workspace.id
    chatbot = await new_chatbot(db_session, owner_id)

    assert await contract.get_chatbot(db_session, other_id, chatbot.id) is None
    assert await contract.get_published_config(db_session, other_id, chatbot.id) is None
    with pytest.raises(ChatbotNotFoundError):
        await contract.publish_draft(db_session, other_id, chatbot.id)
    with pytest.raises(ChatbotNotFoundError):
        await contract.save_draft(db_session, other_id, chatbot.id, config())


async def test_unknown_chatbot_is_not_found(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "bot-unknown")).workspace.id

    with pytest.raises(ChatbotNotFoundError):
        await contract.publish_draft(db_session, workspace_id, uuid4())


async def test_unknown_tools_are_rejected_when_saving(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.chatbot import registry
    from tests.fakes.microapp import manifest

    fake = registry.ManifestRegistry([manifest("echo")])
    monkeypatch.setattr(registry, "get_registry", lambda: fake)
    workspace_id = (await create_workspace(db_session, "bot-tools")).workspace.id
    unknown = ChatbotConfig(instructions="x", enabled_tools=("echo.say", "billing.charge"))

    with pytest.raises(contract.UnknownToolsError, match=r"billing\.charge"):
        await contract.create_chatbot(
            db_session, workspace_id, CreateChatbot(name="Bot", config=unknown)
        )
    chatbot = await contract.create_chatbot(
        db_session,
        workspace_id,
        CreateChatbot(
            name="Bot", config=ChatbotConfig(instructions="x", enabled_tools=("echo.say",))
        ),
    )
    with pytest.raises(contract.UnknownToolsError):
        await contract.save_draft(db_session, workspace_id, chatbot.id, unknown)


async def test_list_chatbots_has_this_workspaces_not_archived_chatbots(
    db_session: AsyncSession,
) -> None:
    mine = (await create_workspace(db_session, "list-mine")).workspace.id
    other = (await create_workspace(db_session, "list-other")).workspace.id
    first = await contract.create_chatbot(
        db_session, mine, CreateChatbot(name="First", config=ChatbotConfig(instructions="x")), None
    )
    second = await contract.create_chatbot(
        db_session, mine, CreateChatbot(name="Second", config=ChatbotConfig(instructions="x")), None
    )
    gone = await contract.create_chatbot(
        db_session, mine, CreateChatbot(name="Gone", config=ChatbotConfig(instructions="x")), None
    )
    await contract.create_chatbot(
        db_session,
        other,
        CreateChatbot(name="Theirs", config=ChatbotConfig(instructions="x")),
        None,
    )
    chatbot = await ChatbotRepository(db_session).get(mine, gone.id)
    assert chatbot is not None
    chatbot.status = ChatbotStatus.ARCHIVED
    await db_session.flush()

    listed = await contract.list_chatbots(db_session, mine)

    assert {c.id for c in listed} == {first.id, second.id}  # not the archived, not theirs
