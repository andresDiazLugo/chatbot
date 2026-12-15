import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.contract import ChannelType
from app.chatbot.responder import Reply, ReplyContext
from app.chatbot.router import (
    DeterministicResponder,
    Route,
    classify,
    deterministic_reply,
)
from app.modules.contacts.contract import IdentityLevel
from app.modules.executions import contract as executions
from app.modules.executions.contract import ExecutionRoute
from tests.factories import create_workspace


@pytest.mark.parametrize(
    "text",
    [
        "Hola",
        "hola!!",
        "  HOLA  ",
        "Buenas",
        "buen día",
        "Buenos días",
        "buenas tardes",
        "hi",
        "Hey!",
    ],
)
def test_greetings_alone_are_greetings(text: str) -> None:
    assert classify(text).route is Route.GREETING


@pytest.mark.parametrize("text", ["ayuda", "Help", "menú", "?", "/help", "/ayuda", "/menu"])
def test_help_requests_are_help(text: str) -> None:
    assert classify(text).route is Route.HELP


def test_start_command_is_a_greeting() -> None:
    assert classify("/start").route is Route.GREETING


def test_unknown_command_is_answered_without_a_model() -> None:
    decision = classify("/borrar_todo")

    assert decision.route is Route.UNKNOWN_COMMAND
    assert decision.command == "borrar_todo"


@pytest.mark.parametrize(
    "text",
    [
        "hola, quiero un turno para mañana",
        "necesito ayuda con mi reserva",
        "¿cuánto sale el corte?",
        "buenas, ¿abren el sábado?",
        "1234",
    ],
)
def test_everything_else_goes_to_the_agent(text: str) -> None:
    assert classify(text).route is Route.AGENT


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("es-AR", "¡Hola! Soy el asistente de Barber Shop"), ("en-US", "Hi! I'm the assistant of")],
)
def test_greeting_reply_uses_the_workspace_locale_and_name(locale: str, expected: str) -> None:
    reply = deterministic_reply(classify("hola"), locale=locale, workspace_name="Barber Shop")

    assert reply is not None
    assert reply.startswith(expected)


def test_unknown_locale_falls_back_to_english() -> None:
    reply = deterministic_reply(classify("help"), locale="pt-BR", workspace_name="X")

    assert reply is not None
    assert "Tell me what you need" in reply


def test_agent_route_has_no_deterministic_reply() -> None:
    assert deterministic_reply(classify("quiero un turno"), locale="es", workspace_name="X") is None


class RecordingFallback:
    def __init__(self) -> None:
        self.calls = 0

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        self.calls += 1
        return Reply(text="from the agent", route=ExecutionRoute.GRAPH)


@pytest.mark.integration
async def test_responder_answers_greetings_itself_and_delegates_the_rest(
    db_session: AsyncSession,
) -> None:
    workspace = (await create_workspace(db_session, "router-ws")).workspace
    fallback = RecordingFallback()
    responder = DeterministicResponder(fallback)
    execution_id = await executions.start_execution(db_session, workspace.id, None, None)

    def context(text: str) -> ReplyContext:
        return ReplyContext(
            workspace_id=workspace.id,
            chatbot_id=workspace.id,
            conversation_id=workspace.id,
            contact_id=workspace.id,
            execution_id=execution_id,
            channel=ChannelType.WHATSAPP,
            identity_level=IdentityLevel.ANONYMOUS,
            text=text,
        )

    greeting = await responder.respond(db_session, context("Hola"))
    delegated = await responder.respond(db_session, context("quiero un turno"))

    assert greeting.text is not None
    assert greeting.text.startswith("¡Hola! Soy el asistente de router-ws")
    assert greeting.route is ExecutionRoute.DETERMINISTIC
    assert delegated.text == "from the agent"
    assert fallback.calls == 1
    events = await executions.list_events(db_session, workspace.id, execution_id)
    assert [(e.event_type, e.payload) for e in events] == [
        ("router.classification.completed", {"route": "GREETING", "command": None}),
        ("router.classification.completed", {"route": "AGENT", "command": None}),
    ]
