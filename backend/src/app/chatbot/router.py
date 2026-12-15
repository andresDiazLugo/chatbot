"""Deterministic router: answers greetings, help, and commands without calling a model.

Only whole-message matches count: "hola" is a greeting, "hola, quiero un turno" goes
to the agent. Anything not matched goes to the agent path (the fallback responder).
"""

import re
import string
import unicodedata
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.responder import Reply, ReplyContext, Responder
from app.modules.executions import contract as executions
from app.modules.executions.contract import ExecutionRoute
from app.modules.workspaces import contract as workspaces
from app.shared.contracts import Contract


class Route(StrEnum):
    GREETING = "GREETING"
    HELP = "HELP"
    UNKNOWN_COMMAND = "UNKNOWN_COMMAND"
    AGENT = "AGENT"


class RouteDecision(Contract):
    route: Route
    command: str | None = None


_GREETINGS = frozenset(
    {
        "hola",
        "buenas",
        "buen dia",
        "buenos dias",
        "buenas tardes",
        "buenas noches",
        "hola buenas",
        "que tal",
        "hola que tal",
        "hi",
        "hello",
        "hey",
        "good morning",
        "good afternoon",
        "good evening",
    }
)
_HELP = frozenset({"ayuda", "help", "menu", "?"})
_COMMANDS = {"start": Route.GREETING, "help": Route.HELP, "ayuda": Route.HELP, "menu": Route.HELP}
_COMMAND = re.compile(r"^/([a-z0-9_]{1,32})$")
_PUNCTUATION = str.maketrans("", "", string.punctuation + "¡¿")


def _normalize(text: str) -> str:
    """Lowercase, without accents, surrounding spaces, or repeated inner spaces."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_accents.split())


def classify(text: str) -> RouteDecision:
    normalized = _normalize(text)

    command = _COMMAND.match(normalized)
    if command is not None:
        name = command.group(1)
        if name in _COMMANDS:
            return RouteDecision(route=_COMMANDS[name], command=name)
        return RouteDecision(route=Route.UNKNOWN_COMMAND, command=name)

    if normalized == "?":
        return RouteDecision(route=Route.HELP)
    words = " ".join(normalized.translate(_PUNCTUATION).split())
    if words in _GREETINGS:
        return RouteDecision(route=Route.GREETING)
    if words in _HELP:
        return RouteDecision(route=Route.HELP)
    return RouteDecision(route=Route.AGENT)


# Replies to the workspace's customers, in the workspace's language.
_REPLIES = {
    "es": {
        Route.GREETING: "¡Hola! Soy el asistente de {name}. ¿En qué puedo ayudarte?",
        Route.HELP: (
            "Escríbeme lo que necesitas con tus palabras, por ejemplo una consulta "
            "o una reserva, y te ayudo."
        ),
        Route.UNKNOWN_COMMAND: (
            "No conozco el comando /{command}. Escribe /ayuda para ver opciones."
        ),
    },
    "en": {
        Route.GREETING: "Hi! I'm the assistant of {name}. How can I help you?",
        Route.HELP: "Tell me what you need in your own words, like a question or a booking.",
        Route.UNKNOWN_COMMAND: "I don't know the command /{command}. Send /help to see options.",
    },
}
_DEFAULT_LANGUAGE = "en"


def deterministic_reply(decision: RouteDecision, locale: str, workspace_name: str) -> str | None:
    """The fixed reply for a decision, or ``None`` when the agent must answer."""
    if decision.route is Route.AGENT:
        return None
    language = locale.split("-")[0].lower()
    replies = _REPLIES.get(language, _REPLIES[_DEFAULT_LANGUAGE])
    return replies[decision.route].format(name=workspace_name, command=decision.command)


class DeterministicResponder:
    """Answers what the router recognizes; delegates everything else to ``fallback``."""

    def __init__(self, fallback: Responder) -> None:
        self._fallback = fallback

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        decision = classify(context.text)
        await executions.record_event(
            session,
            context.workspace_id,
            context.execution_id,
            "router.classification.completed",
            {"route": decision.route.value, "command": decision.command},
        )
        if decision.route is Route.AGENT:
            return await self._fallback.respond(session, context)
        workspace = await workspaces.get_workspace(session, context.workspace_id)
        if workspace is None:
            raise workspaces.WorkspaceNotFoundError(f"Workspace not found: {context.workspace_id}")
        return Reply(
            text=deterministic_reply(decision, workspace.locale, workspace.name),
            route=ExecutionRoute.DETERMINISTIC,
        )
