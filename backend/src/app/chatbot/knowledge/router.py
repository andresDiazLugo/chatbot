"""Admin API of page knowledge: analyze a page, review what it learned, approve it.

Owners and admins write; the other active members read. Every route checks the caller's
membership and that the chatbot belongs to the workspace before it reads a body or touches
a row. The analysis streams server-sent events; everything that can stop it before it starts
(the address, the limits, an analysis already running) is a normal HTTP error instead.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import Field, ValidationError, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot import policy
from app.chatbot.contract import ChatbotNotFoundError
from app.chatbot.knowledge import analysis, review
from app.chatbot.knowledge.analysis import AnalysisDeps, SessionFactory
from app.chatbot.knowledge.contract import (
    AnalysisEvent,
    AnalysisInProgressError,
    ChunkInfo,
    ChunkNotFoundError,
    DraftOnlyError,
    KnowledgeLimitReachedError,
    NothingToApproveError,
    SourceDetail,
    SourceNotFoundError,
    SourceSummary,
)
from app.chatbot.knowledge.fetcher import MAX_URL_CHARS, FetchError, fetch_page
from app.chatbot.policy import ForbiddenError, WorkspaceNotFoundError
from app.chatbot.request_body import BodyTooLargeError, json_body, read_json, validation_failure
from app.config import get_settings
from app.modules.identity.contract import CurrentUser
from app.modules.workspaces import contract as workspaces
from app.shared.contracts import Contract
from app.shared.database import get_session, get_session_factory
from app.shared.errors import AppError

MAX_ANALYZE_BODY_BYTES = 4 * 1024
MAX_EDIT_BODY_BYTES = 64 * 1024

router = APIRouter(
    prefix="/workspaces/{workspace_id}/chatbots/{chatbot_id}/knowledge", tags=["knowledge"]
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def analysis_deps(request: Request) -> AnalysisDeps:
    """What an analysis runs against: the page fetcher and the application's model."""
    settings = get_settings()
    return AnalysisDeps(
        fetch=fetch_page,
        model=getattr(request.app.state, "chat_model", None),
        model_name=settings.llm_model,
        settings=settings,
    )


def analysis_sessions() -> SessionFactory:
    """Where an analysis opens its own short transactions (it holds none while it waits)."""
    return get_session_factory()


DepsDep = Annotated[AnalysisDeps, Depends(analysis_deps)]
SessionsDep = Annotated[SessionFactory, Depends(analysis_sessions)]


class AnalyzeBody(Contract):
    url: str = Field(min_length=1, max_length=MAX_URL_CHARS)


class EditChunkBody(Contract):
    heading: str | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _something_changes(self) -> "EditChunkBody":
        if self.heading is None and self.text is None:
            raise ValueError("send a heading, a text or both")
        return self


async def _authorize(
    session: AsyncSession,
    user: CurrentUser,
    workspace_id: UUID,
    chatbot_id: UUID,
    *,
    write: bool,
) -> None:
    await policy.require_member(session, user, workspace_id, write=write)
    if await chatbots.get_chatbot(session, workspace_id, chatbot_id) is None:
        raise ChatbotNotFoundError("Chatbot not found")


def _sse(event: AnalysisEvent) -> str:
    return f"event: {event.name}\ndata: {json.dumps(event.data, separators=(',', ':'))}\n\n"


class _EventStream(StreamingResponse):
    """A server-sent event response that always ends its analysis: a client that leaves
    cancels the work and removes the draft, even when the response fails before the first
    event was produced."""

    def __init__(
        self, events: AsyncGenerator[AnalysisEvent], release: Callable[[], Awaitable[None]]
    ) -> None:
        self._started = False
        self._release = release
        self._text = self._events_as_text(events)
        super().__init__(
            self._text,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    async def _events_as_text(self, events: AsyncGenerator[AnalysisEvent]) -> AsyncGenerator[str]:
        self._started = True
        async with aclosing(events):
            async for event in events:
                yield _sse(event)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await asyncio.shield(self._text.aclose())
            if not self._started:  # the analysis has nothing of its own to clean up yet
                await asyncio.shield(self._release())


@router.post(
    "/analyze",
    openapi_extra=json_body(AnalyzeBody),
    responses={
        200: {
            "description": "Server-sent events. The schema of each event is "
            "`contracts/events/knowledge-analysis.schema.json`.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def analyze_page(
    workspace_id: UUID,
    chatbot_id: UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    deps: DepsDep,
    sessions: SessionsDep,
) -> StreamingResponse:
    await _authorize(session, user, workspace_id, chatbot_id, write=True)
    data = await read_json(request, AnalyzeBody, MAX_ANALYZE_BODY_BYTES)
    ticket = await analysis.start_analysis(
        session, workspace_id, chatbot_id, user.user_id, data.url, deps.settings
    )
    await session.commit()
    return _EventStream(
        analysis.analyze_page(sessions, ticket, deps),
        lambda: analysis.cancel_analysis(sessions, ticket, deps),
    )


@router.get("/sources")
async def list_sources(
    workspace_id: UUID, chatbot_id: UUID, session: SessionDep, user: CurrentUser
) -> list[SourceSummary]:
    await _authorize(session, user, workspace_id, chatbot_id, write=False)
    return await review.list_sources(session, workspace_id, chatbot_id)


@router.get("/sources/{source_id}")
async def get_source(
    workspace_id: UUID, chatbot_id: UUID, source_id: UUID, session: SessionDep, user: CurrentUser
) -> SourceDetail:
    await _authorize(session, user, workspace_id, chatbot_id, write=False)
    return await review.get_source(session, workspace_id, chatbot_id, source_id)


@router.patch("/sources/{source_id}/chunks/{chunk_id}", openapi_extra=json_body(EditChunkBody))
async def edit_chunk(
    workspace_id: UUID,
    chatbot_id: UUID,
    source_id: UUID,
    chunk_id: UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> ChunkInfo:
    await _authorize(session, user, workspace_id, chatbot_id, write=True)
    body = await read_json(request, EditChunkBody, MAX_EDIT_BODY_BYTES)
    try:
        chunk = await review.edit_chunk(
            session,
            workspace_id,
            chatbot_id,
            source_id,
            chunk_id,
            text=body.text,
            heading=body.heading,
        )
    except ValidationError as error:
        raise validation_failure(error) from error
    await session.commit()
    return chunk


@router.delete("/sources/{source_id}/chunks/{chunk_id}", status_code=204)
async def delete_chunk(
    workspace_id: UUID,
    chatbot_id: UUID,
    source_id: UUID,
    chunk_id: UUID,
    session: SessionDep,
    user: CurrentUser,
) -> None:
    await _authorize(session, user, workspace_id, chatbot_id, write=True)
    await review.delete_chunk(session, workspace_id, chatbot_id, source_id, chunk_id)
    await session.commit()


@router.post("/sources/{source_id}/approve", status_code=204)
async def approve_source(
    workspace_id: UUID, chatbot_id: UUID, source_id: UUID, session: SessionDep, user: CurrentUser
) -> None:
    await _authorize(session, user, workspace_id, chatbot_id, write=True)
    await review.approve_source(session, workspace_id, chatbot_id, source_id, user.user_id)
    await session.commit()


@router.post("/sources/{source_id}/discard-draft", status_code=204)
async def discard_draft(
    workspace_id: UUID, chatbot_id: UUID, source_id: UUID, session: SessionDep, user: CurrentUser
) -> None:
    await _authorize(session, user, workspace_id, chatbot_id, write=True)
    await review.discard_draft(session, workspace_id, chatbot_id, source_id)
    await session.commit()


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(
    workspace_id: UUID, chatbot_id: UUID, source_id: UUID, session: SessionDep, user: CurrentUser
) -> None:
    await _authorize(session, user, workspace_id, chatbot_id, write=True)
    await review.delete_source(session, workspace_id, chatbot_id, source_id)
    await session.commit()


# ------------------------------------------------------------------------ error bodies

_ERRORS: tuple[tuple[type[AppError], int], ...] = (
    (WorkspaceNotFoundError, 404),
    (workspaces.WorkspaceNotFoundError, 404),
    (ChatbotNotFoundError, 404),
    (SourceNotFoundError, 404),
    (ChunkNotFoundError, 404),
    (ForbiddenError, 403),
    (AnalysisInProgressError, 409),
    (NothingToApproveError, 409),
    (DraftOnlyError, 409),
    (KnowledgeLimitReachedError, 429),
    (BodyTooLargeError, 413),
    (FetchError, 422),  # only ``url_not_allowed`` can stop a request before it streams
)


def install_error_handlers(app: FastAPI) -> None:
    for error_class, status in _ERRORS:

        async def handler(request: Request, exc: Exception, status: int = status) -> Response:
            del request
            if not isinstance(exc, AppError):
                raise exc
            return JSONResponse(
                {"error": {"code": exc.code, "message": exc.message}}, status_code=status
            )

        app.add_exception_handler(error_class, handler)
