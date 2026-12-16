"""Tables of page knowledge.

A source is one page of the tenant's site, analyzed for one chatbot. Its chunks carry a
``revision``: re-analyzing writes a new revision as a draft while the active one keeps
answering, and approval swaps them. Only chunks of the active revision are ever searched.
"""

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    ForeignKey,
    Index,
    UniqueConstraint,
    cast,
    func,
    literal,
)
from sqlalchemy.dialects.postgresql import REGCONFIG, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database import WorkspaceOwnedModel, created_at_column, str_enum


class SourceStatus(StrEnum):
    ANALYZING = "ANALYZING"
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    FAILED = "FAILED"


class KnowledgeSource(WorkspaceOwnedModel):
    __tablename__ = "knowledge_sources"
    __table_args__ = (UniqueConstraint("chatbot_id", "url"),)

    chatbot_id: Mapped[UUID] = mapped_column(
        ForeignKey("chatbots.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str]
    title: Mapped[str | None]
    language: Mapped[str]  # a PostgreSQL text search configuration: spanish, english or simple
    status: Mapped[SourceStatus] = mapped_column(str_enum(SourceStatus))
    active_revision: Mapped[int | None]
    draft_revision: Mapped[int | None]
    content_hash: Mapped[str | None]
    analysis_started_at: Mapped[datetime | None]  # set while ANALYZING; old ones are stale
    analyzed_at: Mapped[datetime | None]
    approved_at: Mapped[datetime | None]
    approved_by: Mapped[UUID | None]
    model: Mapped[str | None]
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger, default=0)
    error_code: Mapped[str | None]
    created_at: Mapped[datetime] = created_at_column()


class KnowledgeChunk(WorkspaceOwnedModel):
    """One extracted fact. ``search_vector`` is computed by the service with the source's
    language, and again when a person edits the text."""

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("source_id", "revision", "position"),
        Index("ix_knowledge_chunks_search_vector", "search_vector", postgresql_using="gin"),
    )

    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int]
    position: Mapped[int]
    heading: Mapped[str] = mapped_column(default="")
    text: Mapped[str]
    search_vector: Mapped[Any] = mapped_column(TSVECTOR)
    edited_by_human: Mapped[bool] = mapped_column(default=False)


STALE_AFTER = timedelta(minutes=5)  # an analysis that long without finishing was abandoned


def is_running(source: KnowledgeSource, now: datetime) -> bool:
    """Whether an analysis of ``source`` is in progress: started recently and not finished."""
    started = source.analysis_started_at
    return (
        source.status is SourceStatus.ANALYZING
        and started is not None
        and now - started < STALE_AFTER
    )


def search_vector(language: str, heading: str, text: str) -> ColumnElement[object]:
    """The search vector of a chunk, accent-insensitive, in the source's language."""
    return func.to_tsvector(
        cast(literal(language), REGCONFIG), func.unaccent(literal(f"{heading} {text}"))
    )
