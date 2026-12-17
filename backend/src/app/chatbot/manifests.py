"""Types a micro-app uses to declare itself to the chatbot (ADR-0008, section 2).

Each micro-app's ``manifest.py`` builds one ``Manifest``. The chatbot knows micro-apps
only through these declarations; it never imports their internals.
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.contract import ChannelType
from app.modules.contacts.contract import IdentityLevel
from app.shared.contracts import Contract

_KEY = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


@dataclass(frozen=True)
class ToolContext:
    """What a tool handler receives besides its input. Always scoped to one workspace and to
    the chatbot that is replying."""

    session: AsyncSession
    workspace_id: UUID
    chatbot_id: UUID  # the chatbot that is replying
    conversation_id: UUID
    contact_id: UUID
    execution_id: UUID
    identity_level: IdentityLevel


type ToolHandler = Callable[[ToolContext, Any], Awaitable[Contract]]


class NoSettings(Contract):
    """Settings schema of a micro-app without workspace settings."""


@dataclass(frozen=True)
class ToolSpec:
    """One action the agent may request. The backend enforces every rule here."""

    name: str  # local name; the full name is "<microapp>.<name>"
    description: str  # shown to the model
    input_model: type[Contract]
    output_model: type[Contract]
    handler: ToolHandler
    channels: frozenset[ChannelType] | None = None  # None: every channel
    min_identity_level: IdentityLevel = IdentityLevel.ANONYMOUS
    requires_confirmation: bool = False  # irreversible actions ask the contact first
    permissions: frozenset[str] = frozenset()  # checked once the authorization module exists
    microapp_key: str = ""  # set by the manifest

    def __post_init__(self) -> None:
        if not _KEY.match(self.name):
            raise ValueError(f"Invalid tool name {self.name!r}: use lowercase, digits, _")
        if not self.description.strip():
            raise ValueError(f"Tool {self.name!r} needs a description")

    @property
    def full_name(self) -> str:
        return f"{self.microapp_key}.{self.name}"


@dataclass(frozen=True)
class Manifest:
    key: str
    name: str
    description: str
    agent_instructions: str  # the specialist agent's instruction layer
    tools: tuple[ToolSpec, ...]
    settings_model: type[Contract] = NoSettings  # validates workspace_microapps.settings
    _bound: tuple[ToolSpec, ...] = field(default=(), init=False, repr=False)

    def __post_init__(self) -> None:
        if not _KEY.match(self.key):
            raise ValueError(f"Invalid micro-app key {self.key!r}: use lowercase, digits, _")
        names = [spec.name for spec in self.tools]
        if len(set(names)) != len(names):
            raise ValueError(f"Micro-app {self.key!r} has duplicated tool names")
        bound = tuple(
            ToolSpec(**{**spec.__dict__, "microapp_key": self.key}) for spec in self.tools
        )
        object.__setattr__(self, "_bound", bound)

    def tool_specs(self) -> tuple[ToolSpec, ...]:
        """The tools with their full names (``"<key>.<name>"``)."""
        return self._bound
