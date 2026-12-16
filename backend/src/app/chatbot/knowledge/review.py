"""Read, edit, approve and discard what an analysis produced.

Only ``approve_source`` makes a revision searchable, and it swaps revisions in one
transaction. Every query is scoped by workspace and chatbot, so a guessed id finds nothing.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.chatbot.knowledge.contract import (
    AnalysisInProgressError,
    ChunkInfo,
    ChunkNotFoundError,
    DraftOnlyError,
    NothingToApproveError,
    SourceDetail,
    SourceNotFoundError,
    SourceSummary,
)
from app.chatbot.knowledge.extractor import ExtractedChunk
from app.chatbot.knowledge.models import (
    KnowledgeChunk,
    KnowledgeSource,
    SourceStatus,
    is_running,
    search_vector,
)


def _chunk_info(chunk: KnowledgeChunk) -> ChunkInfo:
    return ChunkInfo(
        id=chunk.id,
        revision=chunk.revision,
        position=chunk.position,
        heading=chunk.heading,
        text=chunk.text,
        edited_by_human=chunk.edited_by_human,
    )


def _count(revision: InstrumentedAttribute[int | None]) -> ColumnElement[int]:
    return (
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(KnowledgeChunk.source_id == KnowledgeSource.id, KnowledgeChunk.revision == revision)
        .scalar_subquery()
    )


def _summary(source: KnowledgeSource, active: int, draft: int) -> SourceSummary:
    return SourceSummary(
        id=source.id,
        url=source.url,
        title=source.title,
        status=source.status,
        active_revision=source.active_revision,
        draft_revision=source.draft_revision,
        active_chunks=active,
        draft_chunks=draft,
        analyzed_at=source.analyzed_at,
        approved_at=source.approved_at,
        cost_micro_usd=source.cost_micro_usd,
        error_code=source.error_code,
    )


async def list_sources(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> list[SourceSummary]:
    rows = await session.execute(
        select(
            KnowledgeSource,
            _count(KnowledgeSource.active_revision),
            _count(KnowledgeSource.draft_revision),
        )
        .where(
            KnowledgeSource.workspace_id == workspace_id, KnowledgeSource.chatbot_id == chatbot_id
        )
        .order_by(KnowledgeSource.url)
    )
    return [_summary(source, active, draft) for source, active, draft in rows.all()]


async def _get(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    source_id: UUID,
    *,
    lock: bool = False,
) -> KnowledgeSource:
    statement = select(KnowledgeSource).where(
        KnowledgeSource.id == source_id,
        KnowledgeSource.workspace_id == workspace_id,
        KnowledgeSource.chatbot_id == chatbot_id,
    )
    source = await session.scalar(statement.with_for_update() if lock else statement)
    if source is None:
        raise SourceNotFoundError("Source not found")
    return source


async def get_source(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, source_id: UUID
) -> SourceDetail:
    source = await _get(session, workspace_id, chatbot_id, source_id)
    chunks = (
        await session.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.source_id == source.id)
            .order_by(KnowledgeChunk.revision, KnowledgeChunk.position)
        )
    ).all()
    active = tuple(_chunk_info(c) for c in chunks if c.revision == source.active_revision)
    draft = tuple(_chunk_info(c) for c in chunks if c.revision == source.draft_revision)
    return SourceDetail(
        **_summary(source, len(active), len(draft)).model_dump(), active=active, draft=draft
    )


def _require_idle(source: KnowledgeSource) -> None:
    if is_running(source, datetime.now(UTC)):
        raise AnalysisInProgressError("This page is being analyzed")


async def _draft_chunk(
    session: AsyncSession, source: KnowledgeSource, chunk_id: UUID
) -> KnowledgeChunk:
    chunk = await session.scalar(
        select(KnowledgeChunk).where(
            KnowledgeChunk.id == chunk_id,
            KnowledgeChunk.source_id == source.id,
            KnowledgeChunk.workspace_id == source.workspace_id,
        )
    )
    if chunk is None:
        raise ChunkNotFoundError("Chunk not found")
    if source.draft_revision is None or chunk.revision != source.draft_revision:
        raise DraftOnlyError("Only the draft can be changed")
    return chunk


async def edit_chunk(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    source_id: UUID,
    chunk_id: UUID,
    *,
    text: str | None,
    heading: str | None,
) -> ChunkInfo:
    """Change a draft chunk's text and/or heading. Raises ``ValueError`` (pydantic's
    ``ValidationError``) when the result breaks the chunk rules."""
    source = await _get(session, workspace_id, chatbot_id, source_id, lock=True)
    _require_idle(source)
    chunk = await _draft_chunk(session, source, chunk_id)
    valid = ExtractedChunk(
        heading=chunk.heading if heading is None else heading,
        text=chunk.text if text is None else text,
    )
    chunk.heading, chunk.text = valid.heading, valid.text
    chunk.search_vector = search_vector(source.language, valid.heading, valid.text)
    chunk.edited_by_human = True
    await session.flush()
    return _chunk_info(chunk)


async def delete_chunk(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, source_id: UUID, chunk_id: UUID
) -> None:
    source = await _get(session, workspace_id, chatbot_id, source_id, lock=True)
    _require_idle(source)
    await session.delete(await _draft_chunk(session, source, chunk_id))
    await session.flush()


async def approve_source(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    source_id: UUID,
    user_id: UUID,
) -> None:
    """Make the draft the active revision and delete the old one, in one transaction."""
    source = await _get(session, workspace_id, chatbot_id, source_id, lock=True)
    _require_idle(source)
    draft = source.draft_revision
    drafted = 0
    if draft is not None and source.status is not SourceStatus.ANALYZING:
        drafted = (
            await session.scalar(
                select(func.count())
                .select_from(KnowledgeChunk)
                .where(KnowledgeChunk.source_id == source.id, KnowledgeChunk.revision == draft)
            )
            or 0
        )
    if draft is None or drafted == 0:
        raise NothingToApproveError("There is no draft with content to approve")
    if source.active_revision is not None:
        await session.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.source_id == source.id,
                KnowledgeChunk.revision == source.active_revision,
            )
        )
    source.active_revision, source.draft_revision = draft, None
    source.status = SourceStatus.ACTIVE
    source.approved_at, source.approved_by = datetime.now(UTC), user_id
    await session.flush()


async def discard_draft(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, source_id: UUID
) -> None:
    """Drop the unapproved draft. A page that was never approved disappears with it."""
    source = await _get(session, workspace_id, chatbot_id, source_id, lock=True)
    _require_idle(source)
    if source.draft_revision is not None:
        await session.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.source_id == source.id,
                KnowledgeChunk.revision == source.draft_revision,
            )
        )
    if source.active_revision is None:
        await session.delete(source)
    else:
        source.draft_revision, source.status = None, SourceStatus.ACTIVE
    await session.flush()


async def delete_source(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, source_id: UUID
) -> None:
    source = await _get(session, workspace_id, chatbot_id, source_id, lock=True)
    _require_idle(source)
    await session.delete(source)
    await session.flush()
