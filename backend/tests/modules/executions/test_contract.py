from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.executions import contract
from app.modules.executions.contract import (
    ExecutionNotFoundError,
    ExecutionRoute,
    ExecutionStatus,
    FinishExecution,
)
from app.shared.redaction import REDACTED
from tests.factories import create_workspace

pytestmark = pytest.mark.integration


async def test_execution_runs_until_finished_with_its_usage(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ex-finish")).workspace.id
    execution_id = await contract.start_execution(db_session, workspace_id, uuid4(), uuid4())

    running = await contract.get_execution(db_session, workspace_id, execution_id)
    finished = await contract.finish_execution(
        db_session,
        workspace_id,
        execution_id,
        FinishExecution(
            status=ExecutionStatus.SUCCEEDED,
            route=ExecutionRoute.GRAPH,
            model="test-model",
            input_tokens=120,
            output_tokens=30,
            cost_micro_usd=45,
        ),
    )

    assert running is not None
    assert running.status is ExecutionStatus.RUNNING
    assert finished.status is ExecutionStatus.SUCCEEDED
    assert finished.route is ExecutionRoute.GRAPH
    assert (finished.input_tokens, finished.output_tokens, finished.cost_micro_usd) == (120, 30, 45)
    assert finished.finished_at is not None


async def test_events_are_numbered_in_order(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ex-order")).workspace.id
    execution_id = await contract.start_execution(db_session, workspace_id, None, None)

    for name in ("router.classification.completed", "message.sent", "execution.finished"):
        await contract.record_event(db_session, workspace_id, execution_id, name, {})

    events = await contract.list_events(db_session, workspace_id, execution_id)
    assert [(e.sequence_number, e.event_type) for e in events] == [
        (1, "router.classification.completed"),
        (2, "message.sent"),
        (3, "execution.finished"),
    ]


async def test_event_payloads_are_sanitized(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "ex-sanitize")).workspace.id
    execution_id = await contract.start_execution(db_session, workspace_id, None, None)

    await contract.record_event(
        db_session, workspace_id, execution_id, "tool.called", {"api_key": "k", "city": "BA"}
    )

    [event] = await contract.list_events(db_session, workspace_id, execution_id)
    assert event.payload == {"api_key": REDACTED, "city": "BA"}


async def test_execution_of_another_workspace_is_not_reachable(db_session: AsyncSession) -> None:
    owner_ws = (await create_workspace(db_session, "ex-owner")).workspace.id
    other_ws = (await create_workspace(db_session, "ex-other")).workspace.id
    execution_id = await contract.start_execution(db_session, owner_ws, None, None)

    assert await contract.get_execution(db_session, other_ws, execution_id) is None
    assert await contract.list_events(db_session, other_ws, execution_id) == []
    with pytest.raises(ExecutionNotFoundError):
        await contract.record_event(db_session, other_ws, execution_id, "x", {})
    with pytest.raises(ExecutionNotFoundError):
        await contract.finish_execution(
            db_session, other_ws, execution_id, FinishExecution(status=ExecutionStatus.FAILED)
        )
