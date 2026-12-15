"""Public contract of the executions module: a trace of every processed message.

An execution is one run of the engine for one incoming message. Its events (router
decision, tool calls, sends) are numbered in order, with sanitized payloads. Token and
cost columns are the base for usage metering. The functions delegate to ``service``;
it is imported inside each function because ``service`` uses the types defined here.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import Field, JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.contracts import Contract
from app.shared.errors import AppError


class ExecutionRoute(StrEnum):
    DETERMINISTIC = "DETERMINISTIC"
    GRAPH = "GRAPH"


class ExecutionStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ExecutionNotFoundError(AppError):
    code = "execution_not_found"


class FinishExecution(Contract):
    status: ExecutionStatus
    route: ExecutionRoute | None = None
    model: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_micro_usd: int = Field(default=0, ge=0)


class ExecutionInfo(Contract):
    id: UUID
    workspace_id: UUID
    conversation_id: UUID | None
    trigger_message_id: UUID | None
    status: ExecutionStatus
    route: ExecutionRoute | None
    model: str | None
    input_tokens: int
    output_tokens: int
    cost_micro_usd: int
    started_at: datetime
    finished_at: datetime | None


class ExecutionEventInfo(Contract):
    sequence_number: int
    event_type: str
    payload: dict[str, JsonValue]
    occurred_at: datetime


async def start_execution(
    session: AsyncSession,
    workspace_id: UUID,
    conversation_id: UUID | None,
    trigger_message_id: UUID | None,
) -> UUID:
    from app.modules.executions import service

    return await service.start_execution(session, workspace_id, conversation_id, trigger_message_id)


async def record_event(
    session: AsyncSession,
    workspace_id: UUID,
    execution_id: UUID,
    event_type: str,
    payload: dict[str, JsonValue],
) -> None:
    """Append an event; the payload is sanitized before it is stored."""
    from app.modules.executions import service

    await service.record_event(session, workspace_id, execution_id, event_type, payload)


async def finish_execution(
    session: AsyncSession, workspace_id: UUID, execution_id: UUID, data: FinishExecution
) -> ExecutionInfo:
    from app.modules.executions import service

    return await service.finish_execution(session, workspace_id, execution_id, data)


async def get_execution(
    session: AsyncSession, workspace_id: UUID, execution_id: UUID
) -> ExecutionInfo | None:
    from app.modules.executions import service

    return await service.get_execution(session, workspace_id, execution_id)


async def list_events(
    session: AsyncSession, workspace_id: UUID, execution_id: UUID
) -> list[ExecutionEventInfo]:
    from app.modules.executions import service

    return await service.list_events(session, workspace_id, execution_id)
