"""Tables owned by the executions module."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.executions.contract import ExecutionRoute, ExecutionStatus
from app.shared.database import WorkspaceOwnedModel, created_at_column, str_enum


class Execution(WorkspaceOwnedModel):
    __tablename__ = "executions"

    conversation_id: Mapped[UUID | None] = mapped_column(index=True)  # by id
    trigger_message_id: Mapped[UUID | None]  # by id
    status: Mapped[ExecutionStatus] = mapped_column(str_enum(ExecutionStatus))
    route: Mapped[ExecutionRoute | None] = mapped_column(str_enum(ExecutionRoute))
    model: Mapped[str | None]
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger, default=0)
    last_sequence_number: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime] = created_at_column()
    finished_at: Mapped[datetime | None]


class ExecutionEvent(WorkspaceOwnedModel):
    __tablename__ = "execution_events"
    __table_args__ = (UniqueConstraint("execution_id", "sequence_number"),)

    execution_id: Mapped[UUID] = mapped_column(ForeignKey("executions.id", ondelete="CASCADE"))
    sequence_number: Mapped[int]
    event_type: Mapped[str]
    payload: Mapped[dict[str, Any]]
    occurred_at: Mapped[datetime] = created_at_column()
