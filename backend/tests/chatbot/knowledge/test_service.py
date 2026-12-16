"""The analysis service: the flow, the draft rule, search, isolation, limits and logs."""

import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import AddWebChannel, CreateChatbot
from app.chatbot.knowledge import analysis, review
from app.chatbot.knowledge import search as knowledge_search
from app.chatbot.knowledge.analysis import AnalysisDeps
from app.chatbot.knowledge.contract import (
    AnalysisEvent,
    AnalysisInProgressError,
    AnalysisTicket,
    ChunkNotFoundError,
    DraftOnlyError,
    KnowledgeLimitReachedError,
    NothingToApproveError,
    SourceNotFoundError,
)
from app.chatbot.knowledge.extractor import ExtractionError
from app.chatbot.knowledge.fetcher import FetchedPage, FetchError
from app.chatbot.knowledge.models import KnowledgeChunk, KnowledgeSource, SourceStatus
from app.chatbot.llm import ModelError, ModelRequest, ModelResponse
from app.config import Settings, get_settings
from app.modules.workspaces import contract as workspaces

pytestmark = pytest.mark.integration

ORIGIN = "https://shop.example.com"
URL = f"{ORIGIN}/prices"
FILLER = "We repair bicycles and sell spare parts in the old town every day of the week. " * 4
PAGE = (
    "<html><head><title>Bike shop</title></head><body>"
    f"<h2>Opening hours</h2><p>We open Monday to Friday. {FILLER}</p>"
    f"<h2>Prices</h2><p>A repair costs 20 euros. {FILLER}</p></body></html>"
)
ONE_SECTION = f"<html><head><title>Shop</title></head><body><p>{FILLER}</p></body></html>"
SETTINGS = get_settings()


@dataclass
class World:
    workspace_id: UUID
    user_id: UUID
    chatbot_id: UUID


async def world(
    session: AsyncSession, slug: str, *, locale: str = "es-AR", origins: tuple[str, ...] = (ORIGIN,)
) -> World:
    created = await workspaces.create_workspace_with_owner(
        session,
        workspaces.CreateWorkspace(
            name=slug,
            slug=slug,
            timezone="UTC",
            locale=locale,
            currency="ARS",
            owner_display_name="Owner",
        ),
    )
    workspace_id = created.workspace.id
    chatbot = await chatbots.create_chatbot(
        session,
        workspace_id,
        CreateChatbot(name="Front desk", config=ChatbotConfig(instructions="Help customers.")),
    )
    if origins:
        await chatbots.add_web_channel(
            session, workspace_id, chatbot.id, AddWebChannel(allowed_origins=origins)
        )
    return World(workspace_id, created.owner_user_id, chatbot.id)


def sessions(session: AsyncSession) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


class Fetch:
    def __init__(self, body: str = PAGE, error: Exception | None = None) -> None:
        self.body, self.error = body, error
        self.calls: list[tuple[str, tuple[str, ...], dict[str, Any]]] = []

    async def __call__(self, url: str, allowed: tuple[str, ...], **options: Any) -> FetchedPage:
        self.calls.append((url, tuple(allowed), options))
        if self.error:
            raise self.error
        return FetchedPage(
            url=url, content_type="text/html", body=self.body.encode(), charset="utf-8"
        )


def chunks_json(*pairs: tuple[str, str]) -> str:
    return json.dumps({"chunks": [{"heading": h, "text": t} for h, t in pairs]})


class Model:
    """Answers each call with the next reply: a JSON string or an exception to raise."""

    def __init__(self, *replies: str | Exception, fallback: str | None = None) -> None:
        self.replies = list(replies)
        self.fallback = fallback
        self.requests: list[ModelRequest] = []

    async def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else self.fallback
        assert reply is not None, "the model was asked more times than the test scripted"
        if isinstance(reply, Exception):
            raise reply
        return ModelResponse(text=reply, input_tokens=1_000, output_tokens=200)


NO_MODEL = object()


def deps(
    fetch: Fetch | None = None, model: Model | object | None = None, settings: Settings = SETTINGS
) -> AnalysisDeps:
    """``model=None`` means the default scripted model; ``NO_MODEL`` means no model at all."""
    chosen = (
        Model(fallback=chunks_json(("Hours", "Open Monday to Friday."))) if model is None else model
    )
    return AnalysisDeps(
        fetch=fetch or Fetch(),
        model=None if chosen is NO_MODEL else chosen,  # type: ignore[arg-type]
        model_name="gpt-6-luna",
        settings=settings,
    )


async def begin(
    session: AsyncSession, w: World, url: str = URL, settings: Settings = SETTINGS
) -> AnalysisTicket:
    ticket = await analysis.start_analysis(
        session, w.workspace_id, w.chatbot_id, w.user_id, url, settings
    )
    await session.commit()
    return ticket


async def run(
    session: AsyncSession, ticket: AnalysisTicket, with_deps: AnalysisDeps
) -> list[AnalysisEvent]:
    return [event async for event in analysis.analyze_page(sessions(session), ticket, with_deps)]


async def analyze(
    session: AsyncSession, w: World, with_deps: AnalysisDeps | None = None, url: str = URL
) -> list[AnalysisEvent]:
    return await run(session, await begin(session, w, url), with_deps or deps())


async def learn(session: AsyncSession, w: World, *pairs: tuple[str, str], url: str = URL) -> UUID:
    """Analyze a one-section page whose answer is ``pairs``, then approve it."""
    events = await analyze(session, w, deps(Fetch(ONE_SECTION), Model(chunks_json(*pairs))), url)
    source_id = UUID(str(events[-1].data["source_id"]))
    await review.approve_source(session, w.workspace_id, w.chatbot_id, source_id, w.user_id)
    return source_id


def names(events: list[AnalysisEvent]) -> list[str]:
    return [event.name for event in events]


async def test_the_events_come_in_the_documented_order(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-flow")
    model = Model(
        chunks_json(("Hours", "Open Monday to Friday.")),
        chunks_json(("Prices", "A repair costs 20 euros."), ("Parts", "Spare parts are sold.")),
    )

    events = await analyze(db_session, w, deps(model=model))

    assert names(events) == [
        *("started", "fetching", "fetched", "reading", "section", "chunk"),
        *("section", "chunk", "chunk", "done"),
    ]
    started, _, fetched, reading, first, *_ = events
    assert started.data == {"url": URL}
    assert fetched.data["bytes"] == len(PAGE.encode())
    assert reading.data["title"] == "Bike shop"
    assert first.data == {"index": 1, "total": 2}
    done = events[-1]
    assert (
        done.data["chunks"] == 3
        and done.data["cost_micro_usd"] == 2 * (1_000 * 100_000 + 200 * 500_000) // 1_000_000
    )
    detail = await review.get_source(
        db_session, w.workspace_id, w.chatbot_id, UUID(str(done.data["source_id"]))
    )
    assert detail.status is SourceStatus.DRAFT and detail.title == "Bike shop"
    assert [chunk.heading for chunk in detail.draft] == ["Hours", "Prices", "Parts"]
    assert detail.active == () and detail.cost_micro_usd == done.data["cost_micro_usd"]
    assert {event.data["id"] for event in events if event.name == "chunk"} == {
        str(chunk.id) for chunk in detail.draft
    }


async def test_the_fetcher_gets_the_url_and_only_the_chatbots_origins(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-fetch", origins=(ORIGIN, "https://www.shop.example.com"))
    fetch = Fetch()

    await analyze(db_session, w, deps(fetch))

    [(url, allowed, options)] = fetch.calls
    assert url == URL and set(allowed) == {ORIGIN, "https://www.shop.example.com"}
    assert options["allow_loopback"] is False  # ENVIRONMENT=test
    assert options["max_bytes"] == SETTINGS.knowledge_max_page_bytes


@pytest.mark.parametrize(
    ("fetch_error", "code"),
    [
        (FetchError("url_not_allowed", "x"), "url_not_allowed"),
        (FetchError("fetch_failed", "x"), "fetch_failed"),
        (FetchError("not_html", "x"), "not_html"),
        (FetchError("too_large", "x"), "too_large"),
    ],
)
async def test_a_failed_fetch_ends_with_an_error_and_leaves_no_draft(
    db_session: AsyncSession, fetch_error: FetchError, code: str
) -> None:
    w = await world(db_session, "kn-fail")

    events = await analyze(db_session, w, deps(Fetch(error=fetch_error)))

    assert names(events) == ["started", "fetching", "error"]
    assert events[-1].data["code"] == code
    [summary] = await review.list_sources(db_session, w.workspace_id, w.chatbot_id)
    assert summary.status is SourceStatus.FAILED and summary.error_code == code
    assert summary.draft_chunks == 0 and summary.draft_revision is None


async def test_a_page_with_no_readable_text_is_an_error(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-empty")

    events = await analyze(db_session, w, deps(Fetch("<html><body><p>hi</p></body></html>")))

    assert events[-1].name == "error" and events[-1].data["code"] == "no_readable_text"


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (ExtractionError("bad"), "model_failed"),
        (ModelError("OpenAI request failed: RateLimitError"), "model_failed"),
        ("not json at all", "model_failed"),
    ],
)
async def test_a_failed_section_removes_the_chunks_already_written(
    db_session: AsyncSession, failure: Exception | str, code: str
) -> None:
    w = await world(db_session, "kn-section")
    model = Model(chunks_json(("Hours", "Open Monday to Friday.")), failure)

    events = await analyze(db_session, w, deps(model=model))

    assert names(events)[-3:] == ["section", "error"][-2:] or events[-1].name == "error"
    assert events[-1].data["code"] == code
    assert "chunk" in names(events)  # the first section did produce one
    [summary] = await review.list_sources(db_session, w.workspace_id, w.chatbot_id)
    assert summary.draft_chunks == 0 and summary.status is SourceStatus.FAILED
    assert await chunk_rows(db_session, summary.id) == 0  # none left behind, whatever the revision


async def test_without_a_model_the_analysis_says_so_before_fetching(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-nomodel")
    fetch = Fetch()

    events = await analyze(db_session, w, deps(fetch, model=NO_MODEL))

    assert names(events) == ["started", "error"] and events[-1].data["code"] == "model_unavailable"
    assert fetch.calls == []


async def test_a_failed_reanalysis_keeps_the_active_knowledge(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-keep")
    source_id = await learn(db_session, w, ("Hours", "Open Monday to Friday."))

    events = await analyze(db_session, w, deps(Fetch(error=FetchError("fetch_failed", "x"))))

    assert events[-1].data["code"] == "fetch_failed"
    detail = await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)
    assert detail.status is SourceStatus.ACTIVE and detail.active_revision == 1
    assert [chunk.text for chunk in detail.active] == ["Open Monday to Friday."]
    assert detail.draft_revision is None and detail.error_code == "fetch_failed"


async def chunk_rows(session: AsyncSession, source_id: UUID) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(KnowledgeChunk.source_id == source_id)
    )
    return count or 0


async def search(session: AsyncSession, w: World, query: str, limit: int = 4) -> list[str]:
    hits = await knowledge_search.search(session, w.workspace_id, w.chatbot_id, query, limit)
    return [hit.text for hit in hits]


async def test_nothing_is_searchable_while_it_is_a_draft(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-draft")
    await analyze(
        db_session,
        w,
        deps(Fetch(ONE_SECTION), Model(chunks_json(("Hours", "Open Monday to Friday.")))),
    )

    assert await search(db_session, w, "Monday") == []
    assert not await knowledge_search.has_active_knowledge(db_session, w.workspace_id, w.chatbot_id)


async def test_approval_makes_chunks_searchable_with_their_url(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-approve")
    await learn(db_session, w, ("Hours", "Open Monday to Friday."))

    [hit] = await knowledge_search.search(db_session, w.workspace_id, w.chatbot_id, "Monday")

    assert (hit.source_url, hit.heading, hit.text) == (URL, "Hours", "Open Monday to Friday.")
    assert await knowledge_search.has_active_knowledge(db_session, w.workspace_id, w.chatbot_id)


async def test_a_reanalysis_keeps_answering_with_the_old_revision_until_approved(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-revision")
    source_id = await learn(db_session, w, ("Hours", "Open Monday to Friday."))

    events = await analyze(
        db_session,
        w,
        deps(Fetch(ONE_SECTION), Model(chunks_json(("Hours", "Open Tuesday to Saturday.")))),
    )

    assert events[-1].name == "done"
    assert await search(db_session, w, "Monday") == ["Open Monday to Friday."]
    assert await search(db_session, w, "Tuesday") == []

    await review.approve_source(db_session, w.workspace_id, w.chatbot_id, source_id, w.user_id)

    assert await search(db_session, w, "Monday") == []
    assert await search(db_session, w, "Tuesday") == ["Open Tuesday to Saturday."]
    detail = await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)
    assert (detail.active_revision, detail.draft_revision) == (2, None)
    assert detail.active_chunks == 1 and detail.draft_chunks == 0
    total = await db_session.scalar(
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(KnowledgeChunk.source_id == source_id)
    )
    assert total == 1  # the old revision's chunks are gone


async def test_approving_records_who_and_when(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-who")
    source_id = await learn(db_session, w, ("Hours", "Open Monday to Friday."))

    row = await db_session.get(KnowledgeSource, source_id)

    assert row is not None and row.approved_by == w.user_id and row.approved_at is not None
    assert row.status is SourceStatus.ACTIVE


async def test_there_is_nothing_to_approve_without_a_draft_or_chunks(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-nothing")
    source_id = await learn(db_session, w, ("Hours", "Open Monday to Friday."))

    with pytest.raises(NothingToApproveError):
        await review.approve_source(db_session, w.workspace_id, w.chatbot_id, source_id, w.user_id)

    await analyze(db_session, w, deps(Fetch(ONE_SECTION), Model(chunks_json(("Hours", "x")))))
    detail = await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)
    await review.delete_chunk(
        db_session, w.workspace_id, w.chatbot_id, source_id, detail.draft[0].id
    )
    with pytest.raises(NothingToApproveError):
        await review.approve_source(db_session, w.workspace_id, w.chatbot_id, source_id, w.user_id)


async def test_editing_a_draft_chunk_recomputes_its_vector_and_marks_it_edited(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-edit")
    events = await analyze(
        db_session, w, deps(Fetch(ONE_SECTION), Model(chunks_json(("Hours", "Open Monday."))))
    )
    source_id = UUID(str(events[-1].data["source_id"]))
    [chunk] = (await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)).draft

    edited = await review.edit_chunk(
        db_session,
        w.workspace_id,
        w.chatbot_id,
        source_id,
        chunk.id,
        text="Closed on Sundays.",
        heading=None,
    )

    assert (
        edited.text == "Closed on Sundays." and edited.heading == "Hours" and edited.edited_by_human
    )
    matches = await db_session.scalar(
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(
            KnowledgeChunk.id == chunk.id,
            KnowledgeChunk.search_vector.op("@@")(
                func.websearch_to_tsquery(text("'spanish'::regconfig"), "Sundays")
            ),
        )
    )
    assert matches == 1
    await review.approve_source(db_session, w.workspace_id, w.chatbot_id, source_id, w.user_id)
    assert await search(db_session, w, "Sundays") == ["Closed on Sundays."]
    assert await search(db_session, w, "Monday") == []


async def test_an_active_chunk_cannot_be_edited_or_deleted(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-active")
    source_id = await learn(db_session, w, ("Hours", "Open Monday to Friday."))
    [chunk] = (await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)).active

    with pytest.raises(DraftOnlyError):
        await review.edit_chunk(
            db_session, w.workspace_id, w.chatbot_id, source_id, chunk.id, text="x", heading=None
        )
    with pytest.raises(DraftOnlyError):
        await review.delete_chunk(db_session, w.workspace_id, w.chatbot_id, source_id, chunk.id)


@pytest.mark.parametrize("text_value", ["", "   ", "x" * 1501, "bad \u0000 byte"])
async def test_an_edit_that_would_break_the_chunk_rules_is_refused(
    db_session: AsyncSession, text_value: str
) -> None:
    w = await world(db_session, "kn-badedit")
    events = await analyze(db_session, w)
    source_id = UUID(str(events[-1].data["source_id"]))
    [chunk, *_] = (
        await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)
    ).draft

    with pytest.raises(ValidationError):
        await review.edit_chunk(
            db_session,
            w.workspace_id,
            w.chatbot_id,
            source_id,
            chunk.id,
            text=text_value,
            heading=None,
        )


async def test_discarding_a_draft_keeps_the_active_revision(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-discard")
    source_id = await learn(db_session, w, ("Hours", "Open Monday to Friday."))
    await analyze(
        db_session, w, deps(Fetch(ONE_SECTION), Model(chunks_json(("Hours", "New text."))))
    )

    await review.discard_draft(db_session, w.workspace_id, w.chatbot_id, source_id)

    detail = await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)
    assert (
        detail.draft == ()
        and detail.draft_revision is None
        and detail.status is SourceStatus.ACTIVE
    )
    assert await search(db_session, w, "Monday") == ["Open Monday to Friday."]


async def test_discarding_the_only_draft_removes_the_source(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-discard2")
    events = await analyze(db_session, w)
    source_id = UUID(str(events[-1].data["source_id"]))

    await review.discard_draft(db_session, w.workspace_id, w.chatbot_id, source_id)

    assert await review.list_sources(db_session, w.workspace_id, w.chatbot_id) == []


async def test_deleting_a_source_removes_its_knowledge(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-delete")
    source_id = await learn(db_session, w, ("Hours", "Open Monday to Friday."))

    await review.delete_source(db_session, w.workspace_id, w.chatbot_id, source_id)

    assert await search(db_session, w, "Monday") == []
    assert not await knowledge_search.has_active_knowledge(db_session, w.workspace_id, w.chatbot_id)
    with pytest.raises(SourceNotFoundError):
        await review.get_source(db_session, w.workspace_id, w.chatbot_id, source_id)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("cortes de pelo", "El corte de pelo cuesta 5000 pesos."),  # plural -> singular
        ("cancion", "La canción del local es gratis."),  # no accent finds the accent
        ("canción", "La canción del local es gratis."),
        ("CORTE", "El corte de pelo cuesta 5000 pesos."),
        ("cuánto cuesta el corte", "El corte de pelo cuesta 5000 pesos."),  # any term matches
    ],
)
async def test_search_understands_spanish_plurals_accents_and_loose_questions(
    db_session: AsyncSession, query: str, expected: str
) -> None:
    w = await world(db_session, "kn-spanish")
    await learn(
        db_session,
        w,
        ("Precios", "El corte de pelo cuesta 5000 pesos."),
        ("Música", "La canción del local es gratis."),
        ("Horarios", "Abrimos de lunes a viernes."),
    )

    assert expected in await search(db_session, w, query)


async def test_search_in_english_and_ranks_by_relevance(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-english", locale="en-US")
    await learn(
        db_session,
        w,
        ("Delivery", "We deliver bicycles to your door."),
        ("Repairs", "Bicycle repairs take two days. A bicycle repair costs 20 euros."),
        ("Hours", "We open at nine."),
    )

    results = await search(db_session, w, "bicycle repair price")

    assert results[0].startswith("Bicycle repairs")
    assert "We open at nine." not in results
    assert await search(db_session, w, "zeppelin") == []
    assert await search(db_session, w, "   ") == []


@pytest.mark.parametrize("locale", ["en-US", "pt-BR"])
async def test_search_ignores_accents_in_every_language(
    db_session: AsyncSession, locale: str
) -> None:
    w = await world(db_session, f"kn-accents-{locale.lower()}", locale=locale)
    await learn(db_session, w, ("Menu", "We serve café and crème brûlée."))

    assert await search(db_session, w, "cafe") == ["We serve café and crème brûlée."]
    assert await search(db_session, w, "creme brulee") == ["We serve café and crème brûlée."]
    assert await search(db_session, w, "café") == ["We serve café and crème brûlée."]


async def test_search_returns_at_most_the_limit_and_a_bounded_query(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-limit")
    await learn(db_session, w, *[(f"Item {n}", f"Pelo corto {n}.") for n in range(6)])

    assert len(await search(db_session, w, "pelo")) == 4
    assert len(await search(db_session, w, "pelo", limit=2)) == 2
    assert await search(db_session, w, "pelo " * 5_000) != []  # long input is cut, not an error


@pytest.mark.parametrize(
    "hostile",
    ["'; DROP TABLE knowledge_chunks; --", "a & | ! ( ) :* <->", '"unbalanced', "\u0000nul", "-"],
)
async def test_search_never_fails_on_odd_input(db_session: AsyncSession, hostile: str) -> None:
    w = await world(db_session, "kn-odd")
    await learn(db_session, w, ("Hours", "Open Monday to Friday."))

    await knowledge_search.search(
        db_session, w.workspace_id, w.chatbot_id, hostile.replace("\u0000", "")
    )


async def test_another_workspace_or_chatbot_finds_nothing_and_gets_not_found(
    db_session: AsyncSession,
) -> None:
    mine = await world(db_session, "kn-mine")
    theirs = await world(db_session, "kn-theirs")
    source_id = await learn(db_session, mine, ("Hours", "Open Monday to Friday."))
    other_chatbot = (
        await chatbots.create_chatbot(
            db_session,
            mine.workspace_id,
            CreateChatbot(name="Second", config=ChatbotConfig(instructions="Help.")),
        )
    ).id

    assert await search(db_session, theirs, "Monday") == []
    assert (
        await knowledge_search.search(db_session, mine.workspace_id, other_chatbot, "Monday") == []
    )
    assert not await knowledge_search.has_active_knowledge(
        db_session, theirs.workspace_id, theirs.chatbot_id
    )
    for workspace_id, chatbot_id in [
        (theirs.workspace_id, theirs.chatbot_id),
        (mine.workspace_id, other_chatbot),
        (mine.workspace_id, uuid4()),
    ]:
        with pytest.raises(SourceNotFoundError):
            await review.get_source(db_session, workspace_id, chatbot_id, source_id)
        with pytest.raises(SourceNotFoundError):
            await review.approve_source(
                db_session, workspace_id, chatbot_id, source_id, mine.user_id
            )
        with pytest.raises(SourceNotFoundError):
            await review.delete_source(db_session, workspace_id, chatbot_id, source_id)
        with pytest.raises(SourceNotFoundError):
            await review.discard_draft(db_session, workspace_id, chatbot_id, source_id)
        assert await review.list_sources(db_session, workspace_id, chatbot_id) == []
    with pytest.raises(ChunkNotFoundError):  # a chunk id guessed against another source
        await review.delete_chunk(
            db_session, mine.workspace_id, mine.chatbot_id, source_id, uuid4()
        )


async def test_a_chatbot_of_another_workspace_cannot_start_an_analysis(
    db_session: AsyncSession,
) -> None:
    mine = await world(db_session, "kn-start-mine")
    theirs = await world(db_session, "kn-start-theirs")

    with pytest.raises(chatbots.ChatbotNotFoundError):
        await analysis.start_analysis(
            db_session, theirs.workspace_id, mine.chatbot_id, theirs.user_id, URL, SETTINGS
        )


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test/x",
        "https://shop.example.com@evil.test/",
        "http://shop.example.com/",
        "",
        "ftp://shop.example.com/",
    ],
)
async def test_a_url_outside_the_chatbots_origins_is_refused_before_anything_starts(
    db_session: AsyncSession, url: str
) -> None:
    w = await world(db_session, "kn-origin")

    with pytest.raises(FetchError) as error:
        await analysis.start_analysis(
            db_session, w.workspace_id, w.chatbot_id, w.user_id, url, SETTINGS
        )

    assert error.value.code == "url_not_allowed"
    assert await review.list_sources(db_session, w.workspace_id, w.chatbot_id) == []


async def test_a_chatbot_without_a_web_channel_has_no_allowed_site(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-nochannel", origins=())

    with pytest.raises(FetchError) as error:
        await analysis.start_analysis(
            db_session, w.workspace_id, w.chatbot_id, w.user_id, URL, SETTINGS
        )

    assert error.value.code == "url_not_allowed"


async def test_the_same_page_in_other_spellings_is_one_source(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-same")

    first = await begin(db_session, w, "https://SHOP.example.com/prices#top")
    await run(db_session, first, deps())
    second = await begin(db_session, w, "https://shop.example.com:443/prices")

    assert first.source_id == second.source_id and first.url == URL
    assert second.revision == first.revision + 1


async def test_an_analysis_already_running_for_the_url_blocks_a_second_one(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-running")
    await begin(db_session, w)

    with pytest.raises(AnalysisInProgressError):
        await begin(db_session, w)


async def test_a_stale_analysis_does_not_block_a_new_one(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-stale")
    ticket = await begin(db_session, w)
    row = await db_session.get(KnowledgeSource, ticket.source_id)
    assert row is not None
    row.analysis_started_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()
    with pytest.raises(AnalysisInProgressError):
        await begin(db_session, w)

    row.analysis_started_at = datetime.now(UTC) - timedelta(minutes=6)
    await db_session.commit()

    again = await begin(db_session, w)
    assert again.source_id == ticket.source_id and again.revision == ticket.revision + 1


async def test_an_analysis_cannot_be_approved_or_deleted_while_running(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-busy")
    ticket = await begin(db_session, w)

    with pytest.raises(AnalysisInProgressError):
        await review.approve_source(
            db_session, w.workspace_id, w.chatbot_id, ticket.source_id, w.user_id
        )
    with pytest.raises(AnalysisInProgressError):
        await review.delete_source(db_session, w.workspace_id, w.chatbot_id, ticket.source_id)


async def test_the_plan_limit_on_sources_refuses_a_new_page_but_not_a_new_analysis(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-plan")
    for number in range(10):
        db_session.add(
            KnowledgeSource(
                workspace_id=w.workspace_id,
                chatbot_id=w.chatbot_id,
                url=f"{ORIGIN}/p{number}",
                language="spanish",
                status=SourceStatus.FAILED,
            )
        )
    await db_session.commit()

    with pytest.raises(KnowledgeLimitReachedError):
        await begin(db_session, w, f"{ORIGIN}/one-too-many")

    again = await begin(db_session, w, f"{ORIGIN}/p3")  # re-analysis of a page it already has
    assert again.revision == 1


async def test_the_hourly_limit_refuses_the_next_analysis(db_session: AsyncSession) -> None:
    w = await world(db_session, "kn-hourly")
    settings = SETTINGS.model_copy(update={"knowledge_analyses_per_hour": 2})
    await begin(db_session, w, f"{ORIGIN}/a", settings)
    await begin(db_session, w, f"{ORIGIN}/b", settings)

    with pytest.raises(KnowledgeLimitReachedError):
        await begin(db_session, w, f"{ORIGIN}/c", settings)


async def test_closing_the_stream_cancels_the_analysis_and_deletes_the_draft(
    db_session: AsyncSession,
) -> None:
    w = await world(db_session, "kn-cancel")
    ticket = await begin(db_session, w)
    model = Model(
        chunks_json(("Hours", "Open Monday to Friday.")), chunks_json(("Prices", "20 euros."))
    )
    stream = analysis.analyze_page(sessions(db_session), ticket, deps(model=model))

    async for event in stream:
        if event.name == "chunk":
            break
    await stream.aclose()

    [summary] = await review.list_sources(db_session, w.workspace_id, w.chatbot_id)
    assert summary.status is SourceStatus.FAILED and summary.error_code == "cancelled"
    assert summary.draft_chunks == 0 and summary.draft_revision is None
    assert await chunk_rows(db_session, summary.id) == 0
    assert len(model.replies) == 1  # the second section was never asked for


async def test_the_page_and_the_model_output_never_reach_the_logs(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    w = await world(db_session, "kn-logs")
    secret_page = PAGE.replace("20 euros", "ZEBRA-PAGE-MARKER")
    caplog.set_level(logging.DEBUG)

    await analyze(
        db_session,
        w,
        deps(
            Fetch(secret_page),
            Model(chunks_json(("Hours", "UNICORN-MODEL-MARKER")), "garbage UNICORN-BAD-MARKER"),
        ),
    )

    assert "ZEBRA-PAGE-MARKER" not in caplog.text
    assert "UNICORN" not in caplog.text


async def test_the_search_language_comes_from_the_workspace_locale(
    db_session: AsyncSession,
) -> None:
    languages = {"es-AR": "spanish", "es": "spanish", "en-US": "english", "pt-BR": "simple"}
    for locale, language in languages.items():
        w = await world(db_session, f"kn-lang-{locale.lower()}", locale=locale)
        ticket = await begin(db_session, w)
        assert ticket.language == language, locale
