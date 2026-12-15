"""Executions business logic."""

from datetime import UTC, datetime
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.executions.contract import (
    ExecutionEventInfo,
    ExecutionInfo,
    ExecutionNotFoundError,
    ExecutionStatus,
    FinishExecution,
)
from app.modules.executions.models import Execution, ExecutionEvent
from app.shared.redaction import sanitize
from app.shared.repository import BaseRepository


class ExecutionRepository(BaseRepository[Execution]):
    model = Execution

    async def take_next_sequence_number(self, workspace_id: UUID, execution_id: UUID) -> int | None:
        """Atomically reserve the next event number, even with concurrent writers."""
        result = await self.session.scalar(
            update(Execution)
            .where(Execution.id == execution_id, Execution.workspace_id == workspace_id)
            .values(last_sequence_number=Execution.last_sequence_number + 1)
            .returning(Execution.last_sequence_number)
        )
        return result


async def start_execution(
    session: AsyncSession,
    workspace_id: UUID,
    conversation_id: UUID | None,
    trigger_message_id: UUID | None,
) -> UUID:
    execution = await ExecutionRepository(session).add(
        Execution(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            trigger_message_id=trigger_message_id,
            status=ExecutionStatus.RUNNING,
        )
    )
    return execution.id


async def record_event(
    session: AsyncSession,
    workspace_id: UUID,
    execution_id: UUID,
    event_type: str,
    payload: dict[str, JsonValue],
) -> None:
    number = await ExecutionRepository(session).take_next_sequence_number(
        workspace_id, execution_id
    )
    if number is None:
        raise ExecutionNotFoundError(f"Execution not found: {execution_id}")
    session.add(
        ExecutionEvent(
            workspace_id=workspace_id,
            execution_id=execution_id,
            sequence_number=number,
            event_type=event_type,
            payload=sanitize(payload),
        )
    )
    await session.flush()


async def finish_execution(
    session: AsyncSession, workspace_id: UUID, execution_id: UUID, data: FinishExecution
) -> ExecutionInfo:
    execution = await ExecutionRepository(session).get(workspace_id, execution_id)
    if execution is None:
        raise ExecutionNotFoundError(f"Execution not found: {execution_id}")
    execution.status = data.status
    execution.route = data.route
    execution.model = data.model
    execution.input_tokens = data.input_tokens
    execution.output_tokens = data.output_tokens
    execution.cost_micro_usd = data.cost_micro_usd
    execution.finished_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(execution)
    return _to_info(execution)


async def get_execution(
    session: AsyncSession, workspace_id: UUID, execution_id: UUID
) -> ExecutionInfo | None:
    execution = await ExecutionRepository(session).get(workspace_id, execution_id)
    if execution is None:
        return None
    await session.refresh(execution)  # the sequence counter is updated in SQL
    return _to_info(execution)


async def list_events(
    session: AsyncSession, workspace_id: UUID, execution_id: UUID
) -> list[ExecutionEventInfo]:
    rows = await session.scalars(
        select(ExecutionEvent)
        .where(
            ExecutionEvent.workspace_id == workspace_id,
            ExecutionEvent.execution_id == execution_id,
        )
        .order_by(ExecutionEvent.sequence_number)
    )
    return [
        ExecutionEventInfo(
            sequence_number=row.sequence_number,
            event_type=row.event_type,
            payload=row.payload,
            occurred_at=row.occurred_at,
        )
        for row in rows
    ]


def _to_info(execution: Execution) -> ExecutionInfo:
    return ExecutionInfo(
        id=execution.id,
        workspace_id=execution.workspace_id,
        conversation_id=execution.conversation_id,
        trigger_message_id=execution.trigger_message_id,
        status=execution.status,
        route=execution.route,
        model=execution.model,
        input_tokens=execution.input_tokens,
        output_tokens=execution.output_tokens,
        cost_micro_usd=execution.cost_micro_usd,
        started_at=execution.started_at,
        finished_at=execution.finished_at,
    )
