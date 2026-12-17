"""Page knowledge written straight into the tables, for tests of what consumes it."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.knowledge.models import (
    KnowledgeChunk,
    KnowledgeSource,
    SourceStatus,
    search_vector,
)


async def add_source(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    url: str,
    *chunks: tuple[str, str],
    approved: bool = True,
    language: str = "english",
) -> UUID:
    """A source with ``(heading, text)`` chunks: approved, or only a draft waiting for it."""
    source = KnowledgeSource(
        workspace_id=workspace_id,
        chatbot_id=chatbot_id,
        url=url,
        language=language,
        status=SourceStatus.ACTIVE if approved else SourceStatus.DRAFT,
        active_revision=1 if approved else None,
        draft_revision=None if approved else 1,
    )
    session.add(source)
    await session.flush()
    source_id = source.id
    for position, (heading, text) in enumerate(chunks):
        session.add(
            KnowledgeChunk(
                workspace_id=workspace_id,
                source_id=source_id,
                revision=1,
                position=position,
                heading=heading,
                text=text,
                search_vector=search_vector(language, heading, text),
            )
        )
    await session.flush()
    return source_id
