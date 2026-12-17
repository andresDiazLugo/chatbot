"""Run a page analysis: check the request, then fetch, read and extract it step by step.

An analysis only ever writes a *draft* revision. It holds no transaction while it waits for
the page or the model: each step commits on its own, and a failure or a closed stream removes
the draft. Page text and model output are never logged and never put in an error message.
"""

import asyncio
import hashlib
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.contract import ChannelStatus, ChannelType, ChatbotNotFoundError
from app.chatbot.knowledge.contract import (
    EVENT_DATA,
    AnalysisEvent,
    AnalysisInProgressError,
    AnalysisTicket,
    KnowledgeLimitReachedError,
)
from app.chatbot.knowledge.extractor import ExtractionError, extract_section
from app.chatbot.knowledge.fetcher import FetchedPage, FetchError, normalize_page_url
from app.chatbot.knowledge.models import (
    KnowledgeChunk,
    KnowledgeSource,
    SourceStatus,
    is_running,
    search_vector,
)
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
    if source is not None and is_running(source, moment):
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


def _event(name: str, **data: object) -> AnalysisEvent:
    """An event whose payload is checked against the published schema (``EVENT_DATA``)."""
    payload = EVENT_DATA[name](**data)
    return AnalysisEvent(name=name, data=payload.model_dump(mode="json"))


async def _locked_source(session: AsyncSession, ticket: AnalysisTicket) -> KnowledgeSource | None:
    """The ticket's source if this analysis still owns it (nobody replaced or deleted it)."""
    source = await session.scalar(
        select(KnowledgeSource).where(KnowledgeSource.id == ticket.source_id).with_for_update()
    )
    if source is None or source.draft_revision != ticket.revision:
        return None
    return source


@dataclass
class _Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def cost(self) -> int:
        return cost_micro_usd(self.model, self.input_tokens, self.output_tokens)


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


async def cancel_analysis(
    session_factory: SessionFactory, ticket: AnalysisTicket, deps: AnalysisDeps
) -> None:
    """Remove the draft of an accepted analysis whose events were never iterated (the
    response ended first), which ``analyze_page`` cannot do because it never started."""
    await _abandon(session_factory, ticket, "cancelled", _Usage(model=deps.model_name))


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
                        search_vector=search_vector(ticket.language, found.heading, found.text),
                    )
                    session.add(row)
                    await session.commit()
                position += 1
                yield _event("chunk", id=chunk_id, heading=found.heading, text=found.text)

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
        yield _event("done", source_id=ticket.source_id, chunks=position, cost_micro_usd=usage.cost)
    except _AnalysisFailedError as failure:
        await _abandon(session_factory, ticket, failure.code, usage)
        yield _event("error", code=failure.code, message=_MESSAGES[failure.code])
    except BaseException as error:
        cancelled = isinstance(error, GeneratorExit | asyncio.CancelledError)
        await asyncio.shield(
            _abandon(session_factory, ticket, "cancelled" if cancelled else "internal_error", usage)
        )
        raise
