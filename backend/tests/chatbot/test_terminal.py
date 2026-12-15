from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import ChatbotNotFoundError, CreateChatbot
from app.chatbot.responder import Reply, ReplyContext
from app.chatbot.router import DeterministicResponder
from app.chatbot.terminal import chat_loop
from app.modules.executions.contract import ExecutionRoute, ExecutionStatus
from app.modules.executions.models import Execution
from tests.factories import create_workspace

pytestmark = pytest.mark.integration


class RememberingAgent:
    """Answers with what it was told before in the same conversation."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.contexts: list[ReplyContext] = []

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        if self.fail:
            raise RuntimeError("model down")
        self.contexts.append(context)
        return Reply(
            text=f"heard {len(self.contexts)}",
            route=ExecutionRoute.GRAPH,
            model="test-model",
            input_tokens=20,
            output_tokens=4,
            cost_micro_usd=4,
        )


class Terminal:
    def __init__(self, *lines: str) -> None:
        self.lines: Iterator[str] = iter(lines)
        self.output: list[str] = []

    def read(self, prompt: str) -> str:
        try:
            return next(self.lines)
        except StopIteration:
            raise EOFError from None

    def write(self, line: str) -> None:
        self.output.append(line)


async def published_chatbot(session: AsyncSession, slug: str) -> tuple[UUID, UUID]:
    workspace_id = (await create_workspace(session, slug)).workspace.id
    chatbot = await chatbots.create_chatbot(
        session, workspace_id, CreateChatbot(name="Bot", config=ChatbotConfig(instructions="x"))
    )
    await chatbots.publish_draft(session, workspace_id, chatbot.id)
    return workspace_id, chatbot.id


async def test_messages_go_through_the_router_and_the_agent(db_session: AsyncSession) -> None:
    workspace_id, chatbot_id = await published_chatbot(db_session, "chat-flow")
    agent = RememberingAgent()
    terminal = Terminal("Hola", "", "¿Qué horarios tienen?", "¿Y los sábados?")

    await chat_loop(
        db_session,
        DeterministicResponder(agent),
        workspace_id,
        chatbot_id,
        terminal.read,
        terminal.write,
    )

    replies = [line for line in terminal.output if line.startswith("bot>")]
    assert replies[0].startswith("bot> ¡Hola! Soy el asistente de chat-flow")
    assert replies[1:] == ["bot> heard 1", "bot> heard 2"]
    assert "GRAPH · test-model · 20+4 tokens · 4 µUSD" in "\n".join(terminal.output)
    # one conversation across turns
    assert len({context.conversation_id for context in agent.contexts}) == 1


async def test_every_message_is_recorded_as_an_execution(db_session: AsyncSession) -> None:
    workspace_id, chatbot_id = await published_chatbot(db_session, "chat-exec")
    terminal = Terminal("Hola", "consulta")

    await chat_loop(
        db_session,
        DeterministicResponder(RememberingAgent()),
        workspace_id,
        chatbot_id,
        terminal.read,
        terminal.write,
    )

    rows = list(
        await db_session.scalars(
            select(Execution)
            .where(Execution.workspace_id == workspace_id)
            .order_by(Execution.started_at)
        )
    )
    assert [(row.route, row.status) for row in rows] == [
        (ExecutionRoute.DETERMINISTIC, ExecutionStatus.SUCCEEDED),
        (ExecutionRoute.GRAPH, ExecutionStatus.SUCCEEDED),
    ]
    assert rows[1].cost_micro_usd == 4
    assert rows[0].conversation_id == rows[1].conversation_id


async def test_a_failing_agent_is_reported_and_the_chat_goes_on(db_session: AsyncSession) -> None:
    workspace_id, chatbot_id = await published_chatbot(db_session, "chat-fail")
    terminal = Terminal("consulta", "Hola")

    await chat_loop(
        db_session,
        DeterministicResponder(RememberingAgent(fail=True)),
        workspace_id,
        chatbot_id,
        terminal.read,
        terminal.write,
    )

    text = "\n".join(terminal.output)
    assert "RuntimeError" in text
    assert "bot> ¡Hola!" in text  # the next message still works
    statuses = list(
        await db_session.scalars(
            select(Execution.status).where(Execution.workspace_id == workspace_id)
        )
    )
    assert ExecutionStatus.FAILED in statuses


async def test_unknown_chatbot_is_an_error(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "chat-unknown")).workspace.id

    with pytest.raises(ChatbotNotFoundError):
        await chat_loop(
            db_session,
            DeterministicResponder(RememberingAgent()),
            workspace_id,
            uuid4(),
            Terminal().read,
            print,
        )
