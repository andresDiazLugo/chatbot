"""Page knowledge: run an analysis, keep drafts and approvals, search what was approved.

Rules this module enforces for every caller (admin API, commands, the search tool):

* every query is scoped by workspace and chatbot, so a guessed id finds nothing;
* an analysis only ever writes a *draft* revision; only ``approve_source`` makes a revision
  searchable, and it swaps revisions in one transaction;
* a long analysis holds no transaction while it waits for the page or the model: each step
  commits on its own, and a failure or a closed stream removes the draft;
* page text and model output are never logged and never put in an error message.
"""

import asyncio
import hashlib
import re
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import ColumnElement, Text, cast, delete, func, literal, select
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.chatbot.contract import ChannelStatus, ChannelType, ChatbotNotFoundError
from app.chatbot.knowledge.contract import (
    AnalysisEvent,
    AnalysisInProgressError,
    AnalysisTicket,
    ChunkInfo,
    ChunkNotFoundError,
    DraftOnlyError,
    KnowledgeLimitReachedError,
    NothingToApproveError,
    SearchHit,
    SourceDetail,
    SourceNotFoundError,
    SourceSummary,
)
from app.chatbot.knowledge.extractor import ExtractedChunk, ExtractionError, extract_section
from app.chatbot.knowledge.fetcher import FetchedPage, FetchError, normalize_page_url
from app.chatbot.knowledge.models import KnowledgeChunk, KnowledgeSource, SourceStatus
from app.chatbot.knowledge.reader import NoReadableTextError, decode_body, read_page
from app.chatbot.llm import ChatModel, ModelError, cost_micro_usd
from app.chatbot.models import ChatbotChannel
from app.chatbot.repository import ChatbotRepository
from app.config import Settings
from app.modules.plans import contract as plans
from app.modules.workspaces import contract as workspaces
from app.shared import ratelimit
from app.shared.locks import lock_workspace_scope

type SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type Fetch = Callable[..., Awaitable[FetchedPage]]

SOURCES_LIMIT = "knowledge_sources"
STALE_AFTER = timedelta(minutes=5)  # an analysis that long without finishing was abandoned
MAX_QUERY_CHARACTERS = 200
_UNSEARCHABLE = re.compile("[\x00-\x1f\x7f]")
_MESSAGES = {
    "url_not_allowed": "This page is not on a site this chatbot is allowed on",
    "fetch_failed": "The page could not be downloaded",
    "not_html": "The address is not a web page",
    "too_large": "The page is too large",
    "no_readable_text": "The page has too little readable text (it may need JavaScript)",
    "model_unavailable": "No language model is configured",
    "model_failed": "The model could not read this page",
    "cancelled": "The analysis was cancelled",
    "internal_error": "The analysis failed",
}


@dataclass(frozen=True)
class AnalysisDeps:
    fetch: Fetch
    model: ChatModel | None
    model_name: str
    settings: Settings


class _AnalysisFailedError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def language_for(locale: str) -> str:
    """The PostgreSQL text-search configuration for a workspace locale."""
    prefix = locale.lower().split("-")[0]
    return {"es": "spanish", "en": "english"}.get(prefix, "simple")


def _vector(language: str, heading: str, text: str) -> ColumnElement[object]:
    return func.to_tsvector(
        cast(literal(language), REGCONFIG), func.unaccent(literal(f"{heading} {text}"))
    )


def _is_running(source: KnowledgeSource, now: datetime) -> bool:
    started = source.analysis_started_at
    return (
        source.status is SourceStatus.ANALYZING
        and started is not None
        and now - started < STALE_AFTER
    )


# ---- starting an analysis ---------------------------------------------------------------


async def _allowed_origins(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID
) -> tuple[str, ...]:
    rows = await session.scalars(
        select(ChatbotChannel.allowed_origins).where(
            ChatbotChannel.workspace_id == workspace_id,
            ChatbotChannel.chatbot_id == chatbot_id,
            ChatbotChannel.type == ChannelType.WEB_WIDGET,
            ChatbotChannel.status == ChannelStatus.ACTIVE,
        )
    )
    return tuple(dict.fromkeys(origin for origins in rows for origin in origins))


async def start_analysis(
    session: AsyncSession,
    workspace_id: UUID,
    chatbot_id: UUID,
    user_id: UUID,
    url: str,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> AnalysisTicket:
    """Check everything an analysis needs and reserve its draft revision. Does not commit:
    the caller commits before streaming. Raises ``ChatbotNotFoundError``, ``FetchError``
    (``url_not_allowed``), ``AnalysisInProgressError`` or ``KnowledgeLimitReachedError``.

    Starting a new analysis of a page replaces its previous unapproved draft."""
    if await ChatbotRepository(session).get(workspace_id, chatbot_id) is None:
        raise ChatbotNotFoundError(f"Chatbot not found: {chatbot_id}")
    workspace = await workspaces.get_workspace(session, workspace_id)
    if workspace is None:
        raise workspaces.WorkspaceNotFoundError(f"Workspace not found: {workspace_id}")
    origins = await _allowed_origins(session, workspace_id, chatbot_id)
    page_url = normalize_page_url(url, origins)

    moment = now or datetime.now(UTC)
    await lock_workspace_scope(session, workspace_id, "knowledge")
    source = await session.scalar(
        select(KnowledgeSource)
        .where(
            KnowledgeSource.workspace_id == workspace_id,
            KnowledgeSource.chatbot_id == chatbot_id,
            KnowledgeSource.url == page_url,
        )
        .with_for_update()
    )
    if source is not None and _is_running(source, moment):
        raise AnalysisInProgressError("This page is already being analyzed")
    if source is None:
        existing = await session.scalar(
            select(func.count())
            .select_from(KnowledgeSource)
            .where(
                KnowledgeSource.workspace_id == workspace_id,
                KnowledgeSource.chatbot_id == chatbot_id,
            )
        )
        limit = await plans.get_limit(session, workspace.plan_key, SOURCES_LIMIT)
        try:
            plans.check_within_limit(SOURCES_LIMIT, limit, existing or 0)
        except plans.PlanLimitExceededError as error:
            raise KnowledgeLimitReachedError(str(error)) from None
    decision = await ratelimit.hit(
        session,
        f"knowledge:{workspace_id}",
        limit=settings.knowledge_analyses_per_hour,
        window_seconds=3600,
        now=moment,
    )
    if not decision.allowed:
        raise KnowledgeLimitReachedError(
            f"Too many analyses this hour; try again in {decision.retry_after_seconds} seconds"
        )

    language = language_for(workspace.locale)
    if source is None:
        source = KnowledgeSource(
            workspace_id=workspace_id,
            chatbot_id=chatbot_id,
            url=page_url,
            language=language,
            status=SourceStatus.ANALYZING,
        )
        session.add(source)
    elif source.draft_revision is not None:
        await session.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.source_id == source.id,
                KnowledgeChunk.revision == source.draft_revision,
            )
        )
    revision = max(source.active_revision or 0, source.draft_revision or 0) + 1
    source.language = language
    source.status = SourceStatus.ANALYZING
    source.draft_revision = revision
    source.analysis_started_at = moment
    source.error_code = None
    await session.flush()
    return AnalysisTicket(
        source_id=source.id,
        workspace_id=workspace_id,
        chatbot_id=chatbot_id,
        user_id=user_id,
        revision=revision,
        url=page_url,
        language=language,
        allowed_origins=origins,
    )


# ---- running an analysis ----------------------------------------------------------------


def _event(name: str, **data: JsonValue) -> AnalysisEvent:
    return AnalysisEvent(name=name, data=data)


async def _locked_source(session: AsyncSession, ticket: AnalysisTicket) -> KnowledgeSource | None:
    """The ticket's source if this analysis still owns it (nobody replaced or deleted it)."""
    source = await session.scalar(
        select(KnowledgeSource).where(KnowledgeSource.id == ticket.source_id).with_for_update()
    )
    if source is None or source.draft_revision != ticket.revision:
        return None
    return source


async def _abandon(
    session_factory: SessionFactory, ticket: AnalysisTicket, code: str, usage: "_Usage"
) -> None:
    async with session_factory() as session:
        source = await _locked_source(session, ticket)
        if source is None:
            return
        await session.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.source_id == source.id, KnowledgeChunk.revision == ticket.revision
            )
        )
        source.draft_revision = None
        source.analysis_started_at = None
        source.error_code = code
        source.input_tokens, source.output_tokens = usage.input_tokens, usage.output_tokens
        source.cost_micro_usd = usage.cost
        source.status = (
            SourceStatus.ACTIVE if source.active_revision is not None else SourceStatus.FAILED
        )
        await session.commit()


@dataclass
class _Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def cost(self) -> int:
        return cost_micro_usd(self.model, self.input_tokens, self.output_tokens)


async def analyze_page(
    session_factory: SessionFactory, ticket: AnalysisTicket, deps: AnalysisDeps
) -> AsyncGenerator[AnalysisEvent]:
    """Run an analysis the caller accepted with ``start_analysis`` (and committed), yielding
    its events. Failures end with an ``error`` event and no draft; closing the iterator early
    cancels the analysis and deletes the draft."""
    settings = deps.settings
    usage = _Usage(model=deps.model_name)
    try:
        yield _event("started", url=ticket.url)
        if deps.model is None:
            raise _AnalysisFailedError("model_unavailable")
        yield _event("fetching")
        try:
            page = await deps.fetch(
                ticket.url,
                ticket.allowed_origins,
                allow_loopback=settings.environment == "local",
                timeout_seconds=settings.knowledge_fetch_timeout_seconds,
                max_bytes=settings.knowledge_max_page_bytes,
            )
        except FetchError as error:
            raise _AnalysisFailedError(error.code) from None
        yield _event("fetched", bytes=len(page.body))
        try:
            text = read_page(decode_body(page), max_sections=settings.knowledge_max_sections)
        except NoReadableTextError:
            raise _AnalysisFailedError("no_readable_text") from None
        yield _event(
            "reading", title=text.title, characters=text.characters, truncated=text.truncated
        )

        position = 0
        total = len(text.sections)
        for index, section in enumerate(text.sections, start=1):
            yield _event("section", index=index, total=total)
            try:
                extraction = await extract_section(deps.model, deps.model_name, text.title, section)
            except (ExtractionError, ModelError):
                raise _AnalysisFailedError("model_failed") from None
            usage.input_tokens += extraction.input_tokens
            usage.output_tokens += extraction.output_tokens
            for found in extraction.chunks:
                chunk_id = uuid4()
                async with session_factory() as session:
                    row = KnowledgeChunk(
                        id=chunk_id,
                        workspace_id=ticket.workspace_id,
                        source_id=ticket.source_id,
                        revision=ticket.revision,
                        position=position,
                        heading=found.heading,
                        text=found.text,
                        search_vector=_vector(ticket.language, found.heading, found.text),
                    )
                    session.add(row)
                    await session.commit()
                position += 1
                yield _event("chunk", id=str(chunk_id), heading=found.heading, text=found.text)

        async with session_factory() as session:
            source = await _locked_source(session, ticket)
            if source is None:
                raise _AnalysisFailedError("cancelled")
            digest = hashlib.sha256("\n".join(s.text for s in text.sections).encode()).hexdigest()
            source.status = (
                SourceStatus.DRAFT if source.active_revision is None else SourceStatus.ACTIVE
            )
            source.title = text.title or None
            source.content_hash = digest
            source.analyzed_at = datetime.now(UTC)
            source.analysis_started_at = None
            source.model = deps.model_name
            source.input_tokens, source.output_tokens = usage.input_tokens, usage.output_tokens
            source.cost_micro_usd = usage.cost
            source.error_code = None
            await session.commit()
        yield _event(
            "done", source_id=str(ticket.source_id), chunks=position, cost_micro_usd=usage.cost
        )
    except _AnalysisFailedError as failure:
        await _abandon(session_factory, ticket, failure.code, usage)
        yield _event("error", code=failure.code, message=_MESSAGES[failure.code])
    except BaseException as error:
        cancelled = isinstance(error, GeneratorExit | asyncio.CancelledError)
        await asyncio.shield(
            _abandon(session_factory, ticket, "cancelled" if cancelled else "internal_error", usage)
        )
        raise


# ---- reading, editing and approving ----------------------------------------------------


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
    if _is_running(source, datetime.now(UTC)):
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
    chunk.search_vector = _vector(source.language, valid.heading, valid.text)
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


# ---- searching ---------------------------------------------------------------------------


async def has_active_knowledge(session: AsyncSession, workspace_id: UUID, chatbot_id: UUID) -> bool:
    found = await session.scalar(
        select(KnowledgeSource.id)
        .where(
            KnowledgeSource.workspace_id == workspace_id,
            KnowledgeSource.chatbot_id == chatbot_id,
            KnowledgeSource.active_revision.is_not(None),
        )
        .limit(1)
    )
    return found is not None


async def search(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, query: str, limit: int = 4
) -> list[SearchHit]:
    """The best-matching *approved* chunks of this chatbot. Any word of the question may
    match (accents and plural forms included); chunks matching more words rank first."""
    cleaned = " ".join(_UNSEARCHABLE.sub(" ", query).split())[:MAX_QUERY_CHARACTERS]
    if not cleaned:
        return []
    strict = func.websearch_to_tsquery(
        cast(KnowledgeSource.language, REGCONFIG), func.unaccent(cleaned)
    )
    loose = cast(func.replace(cast(strict, Text), " & ", " | "), TSQUERY)
    rows = await session.execute(
        select(KnowledgeSource.url, KnowledgeChunk.heading, KnowledgeChunk.text)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .where(
            KnowledgeSource.workspace_id == workspace_id,
            KnowledgeSource.chatbot_id == chatbot_id,
            KnowledgeChunk.workspace_id == workspace_id,
            KnowledgeChunk.revision == KnowledgeSource.active_revision,
            KnowledgeChunk.search_vector.op("@@")(loose),
        )
        .order_by(func.ts_rank_cd(KnowledgeChunk.search_vector, loose).desc(), KnowledgeChunk.id)
        .limit(max(1, min(limit, 10)))
    )
    return [
        SearchHit(source_url=url, heading=heading, text=text) for url, heading, text in rows.all()
    ]
