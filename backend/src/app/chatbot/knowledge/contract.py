"""What the rest of the chatbot module (router, tool, commands) sees of page knowledge."""

from datetime import datetime
from uuid import UUID

from pydantic import JsonValue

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
