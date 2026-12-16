"""What decides the reply to an incoming message.

``router.DeterministicResponder`` answers simple messages and hands the rest to a
fallback: ``supervisor.SupervisorResponder``, or ``PlaceholderResponder`` when no model
is configured.
"""

from typing import Protocol
from uuid import UUID

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.contract import ChannelType
from app.modules.contacts.contract import IdentityLevel
from app.modules.executions.contract import ExecutionRoute
from app.shared.contracts import Contract


class ReplyContext(Contract):
    workspace_id: UUID
    chatbot_id: UUID
    conversation_id: UUID
    contact_id: UUID
    execution_id: UUID  # responders record their decisions as events of this execution
    channel: ChannelType
    identity_level: IdentityLevel  # the contact's, decides which tools are allowed
    text: str
    page_context: str | None = None  # reference data about the page; never instructions


class Reply(Contract):
    text: str | None  # None: send nothing
    route: ExecutionRoute
    model: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_micro_usd: int = Field(default=0, ge=0)
    failed: bool = False  # the text is a fallback after an error; the execution fails


class Responder(Protocol):
    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply: ...


class PlaceholderResponder:
    """Stands in for the agent path (GRAPH route) when no model is configured."""

    TEXT = "Got your message. This assistant is still being set up."

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        return Reply(text=self.TEXT, route=ExecutionRoute.GRAPH)
