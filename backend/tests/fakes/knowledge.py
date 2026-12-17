"""Page knowledge written straight into the tables, and the fakes an analysis runs against."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.knowledge.fetcher import FetchedPage
from app.chatbot.knowledge.models import (
    KnowledgeChunk,
    KnowledgeSource,
    SourceStatus,
    search_vector,
)
from app.chatbot.llm import ModelRequest, ModelResponse

FILLER = "We repair bicycles and sell spare parts in the old town every day of the week. " * 4
PAGE = (
    "<html><head><title>Bike shop</title></head><body>"
    f"<h2>Opening hours</h2><p>We open Monday to Friday. {FILLER}</p>"
    f"<h2>Prices</h2><p>A repair costs 20 euros. {FILLER}</p></body></html>"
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
