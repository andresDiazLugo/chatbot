"""Typed configuration of one chatbot version, stored as JSONB in ``chatbot_versions``.

Workspace and platform instruction layers are added at runtime; this holds only what
the tenant configures for the chatbot.
"""

from typing import Annotated, Self

from pydantic import Field, model_validator

from app.modules.contacts.contract import IdentityLevel
from app.shared.contracts import Contract

# A micro-app tool, by manifest name: "<microapp>.<tool>", e.g. "appointments.book".
# Custom HTTP tools (MVP step 4) will add their own reference format.
ToolName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$", max_length=80)]


class ModelSettings(Contract):
    name: str | None = Field(default=None, description="None uses the platform default model")
    temperature: float = Field(default=0.3, ge=0, le=1)
    max_output_tokens: int = Field(default=1024, ge=64, le=8192)


class IdentityPolicy(Contract):
    allow_anonymous: bool = True
    tool_requirements: dict[ToolName, IdentityLevel] = Field(
        default_factory=dict,
        description="Minimum identity level a contact needs before each tool runs",
    )


class ChatbotConfig(Contract):
    instructions: str = Field(min_length=1, max_length=8000)
    model: ModelSettings = ModelSettings()
    enabled_tools: tuple[ToolName, ...] = ()
    identity: IdentityPolicy = IdentityPolicy()

    @model_validator(mode="after")
    def tools_are_consistent(self) -> Self:
        if len(set(self.enabled_tools)) != len(self.enabled_tools):
            raise ValueError("enabled_tools contains duplicated tools")
        not_enabled = set(self.identity.tool_requirements) - set(self.enabled_tools)
        if not_enabled:
            raise ValueError(f"Identity requirements for tools not enabled: {sorted(not_enabled)}")
        return self
