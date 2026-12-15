"""What decides the reply to an incoming message.

``router.DeterministicResponder`` answers simple messages and hands the rest to a
fallback: ``PlaceholderResponder`` until the LangGraph supervisor (issue #15) exists.
"""

from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.contracts import Contract


class ReplyContext(Contract):
    workspace_id: UUID
    chatbot_id: UUID
    conversation_id: UUID
    contact_id: UUID
    text: str


class Responder(Protocol):
    async def respond(self, session: AsyncSession, context: ReplyContext) -> str | None:
        """Return the reply text, or ``None`` to send nothing."""
        ...


class PlaceholderResponder:
    REPLY = "Got your message. This assistant is still being set up."

    async def respond(self, session: AsyncSession, context: ReplyContext) -> str | None:
        return self.REPLY
