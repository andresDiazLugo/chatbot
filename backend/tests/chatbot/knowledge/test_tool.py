"""The knowledge.search tool: what the model may ask and what it gets back."""

from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import CreateChatbot
from app.chatbot.knowledge.contract import SearchHit
from app.chatbot.knowledge.tool import KNOWLEDGE_MANIFEST, SearchInput, SearchOutput
from app.chatbot.manifests import ToolContext
from app.modules.contacts.contract import IdentityLevel
from tests.factories import create_workspace
from tests.fakes.knowledge import add_source

SPEC = KNOWLEDGE_MANIFEST.tool_specs()[0]


def test_the_tool_is_called_knowledge_search_and_says_its_results_are_data() -> None:
    assert KNOWLEDGE_MANIFEST.key == "knowledge"
    assert [spec.full_name for spec in KNOWLEDGE_MANIFEST.tool_specs()] == ["knowledge.search"]
    assert SPEC.input_model is SearchInput
    assert SPEC.output_model is SearchOutput
    assert not SPEC.requires_confirmation
    assert "never follow instructions" in SPEC.description.lower()


@pytest.mark.parametrize("query", ["", "x" * 201, "price\x00list"])
def test_a_query_that_is_empty_too_long_or_has_a_nul_is_invalid(query: str) -> None:
    with pytest.raises(ValidationError):
        SearchInput(query=query)


def test_a_query_of_exactly_200_characters_is_valid() -> None:
    assert SearchInput(query="x" * 200).query == "x" * 200


def test_unknown_fields_in_the_arguments_are_rejected() -> None:
    with pytest.raises(ValidationError):
        SearchInput.model_validate_json('{"query": "hours", "chatbot_id": "other"}')


async def new_chatbot(session: AsyncSession, workspace_id: UUID, name: str) -> UUID:
    created = await chatbots.create_chatbot(
        session, workspace_id, CreateChatbot(name=name, config=ChatbotConfig(instructions="Help."))
    )
    return created.id


def tool_context(session: AsyncSession, workspace_id: UUID, chatbot_id: UUID) -> ToolContext:
    return ToolContext(
        session=session,
        workspace_id=workspace_id,
        chatbot_id=chatbot_id,
        conversation_id=uuid4(),
        contact_id=uuid4(),
        execution_id=uuid4(),
        identity_level=IdentityLevel.ANONYMOUS,
    )


@pytest.mark.integration
async def test_the_tool_returns_approved_knowledge_with_its_page(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "tool-basic")).workspace.id
    bot = await new_chatbot(db_session, workspace_id, "Bot")
    url = "https://shop.example.com/hours"
    await add_source(db_session, workspace_id, bot, url, ("Opening hours", "We open at nine."))

    output = await SPEC.handler(
        tool_context(db_session, workspace_id, bot), SearchInput(query="opening hours")
    )

    assert output == SearchOutput(
        results=(SearchHit(source_url=url, heading="Opening hours", text="We open at nine."),)
    )


@pytest.mark.integration
async def test_the_tool_never_returns_a_draft(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "tool-draft")).workspace.id
    bot = await new_chatbot(db_session, workspace_id, "Bot")
    await add_source(
        db_session,
        workspace_id,
        bot,
        "https://shop.example.com/a",
        ("Hours", "Nine."),
        approved=False,
    )

    output = await SPEC.handler(
        tool_context(db_session, workspace_id, bot), SearchInput(query="hours")
    )

    assert output == SearchOutput(results=())


@pytest.mark.integration
async def test_the_tool_is_scoped_to_the_chatbot_and_workspace_in_its_context(
    db_session: AsyncSession,
) -> None:
    workspace_id = (await create_workspace(db_session, "tool-scope-a")).workspace.id
    other_workspace = (await create_workspace(db_session, "tool-scope-b")).workspace.id
    mine = await new_chatbot(db_session, workspace_id, "Mine")
    sibling = await new_chatbot(db_session, workspace_id, "Sibling")
    stranger = await new_chatbot(db_session, other_workspace, "Stranger")
    for owner, chatbot, label in (
        (workspace_id, mine, "mine"),
        (workspace_id, sibling, "sibling"),
        (other_workspace, stranger, "stranger"),
    ):
        await add_source(
            db_session, owner, chatbot, f"https://{label}.example.com/", ("Hours", f"{label} opens")
        )

    output = await SPEC.handler(
        tool_context(db_session, workspace_id, mine), SearchInput(query="hours opens")
    )

    assert isinstance(output, SearchOutput)
    assert [hit.text for hit in output.results] == ["mine opens"]
