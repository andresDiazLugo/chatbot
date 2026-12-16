"""Storage of page knowledge: sources, chunks, their vectors and the plan limit."""

from uuid import UUID

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import CreateChatbot
from app.chatbot.knowledge.models import KnowledgeChunk, KnowledgeSource, SourceStatus
from app.chatbot.models import Chatbot
from app.modules.plans import contract as plans
from tests.factories import create_workspace

pytestmark = pytest.mark.integration
URL = "https://shop.example.com/prices"


async def chatbot_in(session: AsyncSession, workspace_id: UUID, name: str = "Front desk") -> UUID:
    chatbot = await contract.create_chatbot(
        session,
        workspace_id,
        CreateChatbot(name=name, config=ChatbotConfig(instructions="Help customers.")),
    )
    return chatbot.id


def source(workspace_id: UUID, chatbot_id: UUID, url: str = URL) -> KnowledgeSource:
    return KnowledgeSource(
        workspace_id=workspace_id,
        chatbot_id=chatbot_id,
        url=url,
        language="spanish",
        status=SourceStatus.DRAFT,
        draft_revision=1,
    )


async def test_source_and_chunk_round_trip_with_the_search_vector(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "kn-round")).workspace.id
    chatbot_id = await chatbot_in(db_session, workspace_id)
    row = source(workspace_id, chatbot_id)
    db_session.add(row)
    await db_session.flush()
    db_session.add(
        KnowledgeChunk(
            workspace_id=workspace_id,
            source_id=row.id,
            revision=1,
            position=0,
            heading="Precios",
            text="El corte de pelo cuesta 5000 pesos.",
            search_vector=func.to_tsvector("spanish", "Precios El corte de pelo cuesta 5000"),
        )
    )
    await db_session.flush()

    found = await db_session.scalars(
        select(KnowledgeChunk).where(
            KnowledgeChunk.search_vector.op("@@")(func.websearch_to_tsquery("spanish", "cortes"))
        )
    )

    assert [chunk.heading for chunk in found] == ["Precios"]
    assert row.input_tokens == 0 and row.cost_micro_usd == 0
    assert row.status is SourceStatus.DRAFT


async def test_deleting_a_chatbot_deletes_its_sources_and_chunks(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "kn-cascade")).workspace.id
    chatbot_id = await chatbot_in(db_session, workspace_id)
    row = source(workspace_id, chatbot_id)
    db_session.add(row)
    await db_session.flush()
    db_session.add(
        KnowledgeChunk(
            workspace_id=workspace_id,
            source_id=row.id,
            revision=1,
            position=0,
            heading="",
            text="Open on weekdays.",
            search_vector=func.to_tsvector("english", "Open on weekdays."),
        )
    )
    await db_session.flush()

    await db_session.execute(delete(Chatbot).where(Chatbot.id == chatbot_id))

    assert await db_session.scalar(select(func.count()).select_from(KnowledgeSource)) == 0
    assert await db_session.scalar(select(func.count()).select_from(KnowledgeChunk)) == 0


async def test_one_url_per_chatbot(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "kn-unique")).workspace.id
    first = await chatbot_in(db_session, workspace_id, "First")
    second = await chatbot_in(db_session, workspace_id, "Second")
    db_session.add(source(workspace_id, first))
    db_session.add(source(workspace_id, second))  # the same url for another chatbot is fine
    await db_session.flush()

    db_session.add(source(workspace_id, first))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_a_chunk_position_is_unique_per_source_and_revision(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "kn-position")).workspace.id
    chatbot_id = await chatbot_in(db_session, workspace_id)
    row = source(workspace_id, chatbot_id)
    db_session.add(row)
    await db_session.flush()

    def chunk(revision: int, position: int) -> KnowledgeChunk:
        return KnowledgeChunk(
            workspace_id=workspace_id,
            source_id=row.id,
            revision=revision,
            position=position,
            heading="",
            text="x",
            search_vector=func.to_tsvector("simple", "x"),
        )

    db_session.add_all([chunk(1, 0), chunk(2, 0)])  # the same position in another revision is fine
    await db_session.flush()
    db_session.add(chunk(1, 0))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_the_knowledge_sources_plan_limit_exists_for_the_free_plan(
    db_session: AsyncSession,
) -> None:
    assert await plans.get_limit(db_session, "free", "knowledge_sources") == 10
