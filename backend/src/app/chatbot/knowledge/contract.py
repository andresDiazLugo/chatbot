"""What the rest of the chatbot module (router, tool, commands) sees of page knowledge."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, JsonValue

from app.chatbot.knowledge.models import SourceStatus
from app.shared.contracts import Contract
from app.shared.errors import AppError


class SourceNotFoundError(AppError):
    code = "source_not_found"


class ChunkNotFoundError(AppError):
    code = "chunk_not_found"


class AnalysisInProgressError(AppError):
    code = "analysis_in_progress"


class KnowledgeLimitReachedError(AppError):
    code = "limit_reached"


class NothingToApproveError(AppError):
    code = "nothing_to_approve"


class DraftOnlyError(AppError):
    code = "draft_only"


class ChunkInfo(Contract):
    id: UUID
    revision: int
    position: int
    heading: str
    text: str
    edited_by_human: bool


class SourceSummary(Contract):
    id: UUID
    url: str
    title: str | None
    status: SourceStatus
    active_revision: int | None
    draft_revision: int | None
    active_chunks: int
    draft_chunks: int
    analyzed_at: datetime | None
    approved_at: datetime | None
    cost_micro_usd: int
    error_code: str | None


class SourceDetail(SourceSummary):
    active: tuple[ChunkInfo, ...]
    draft: tuple[ChunkInfo, ...]


class SearchHit(Contract):
    source_url: str
    heading: str
    text: str


class AnalysisEvent(Contract):
    """One step of an analysis, as the dashboard shows it (``name`` and ``data`` are the
    server-sent event and its JSON payload)."""

    name: str
    data: dict[str, JsonValue]


class AnalysisTicket(Contract):
    """An analysis that was accepted and is ready to run: checks and limits already passed."""

    source_id: UUID
    workspace_id: UUID
    chatbot_id: UUID
    user_id: UUID
    revision: int
    url: str
    language: str
    allowed_origins: tuple[str, ...]


# ------------------------------------------------------------------ streamed event schema
# The analysis streams ``event: <name>`` and one JSON ``data:`` line per step. These models
# are what the dashboard may rely on; they are exported to ``contracts/`` and every event the
# service emits is built through them.


class StartedData(Contract):
    url: str


class FetchingData(Contract):
    pass


class FetchedData(Contract):
    bytes: int


class ReadingData(Contract):
    title: str
    characters: int
    truncated: bool


class SectionData(Contract):
    index: int
    total: int


class ChunkData(Contract):
    id: UUID
    heading: str
    text: str


class DoneData(Contract):
    source_id: UUID
    chunks: int
    cost_micro_usd: int


class ErrorData(Contract):
    code: str
    message: str


EVENT_DATA: dict[str, type[Contract]] = {
    "started": StartedData,
    "fetching": FetchingData,
    "fetched": FetchedData,
    "reading": ReadingData,
    "section": SectionData,
    "chunk": ChunkData,
    "done": DoneData,
    "error": ErrorData,
}


class StartedEvent(Contract):
    name: Literal["started"] = "started"
    data: StartedData


class FetchingEvent(Contract):
    name: Literal["fetching"] = "fetching"
    data: FetchingData


class FetchedEvent(Contract):
    name: Literal["fetched"] = "fetched"
    data: FetchedData


class ReadingEvent(Contract):
    name: Literal["reading"] = "reading"
    data: ReadingData


class SectionEvent(Contract):
    name: Literal["section"] = "section"
    data: SectionData


class ChunkEvent(Contract):
    name: Literal["chunk"] = "chunk"
    data: ChunkData


class DoneEvent(Contract):
    name: Literal["done"] = "done"
    data: DoneData


class ErrorEvent(Contract):
    name: Literal["error"] = "error"
    data: ErrorData


AnalysisMessage = Annotated[
    StartedEvent
    | FetchingEvent
    | FetchedEvent
    | ReadingEvent
    | SectionEvent
    | ChunkEvent
    | DoneEvent
    | ErrorEvent,
    Field(discriminator="name"),
]
