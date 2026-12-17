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


class PromptSections(Contract):
    """The fixed parts of a chatbot's prompt. The platform decides which sections exist, their
    order and their titles; the tenant only writes the text of each one."""

    role: str = Field(default="", max_length=1000, description="Who the bot is and what it is for")
    tone: str = Field(default="", max_length=500, description="How it speaks")
    business: str = Field(
        default="", max_length=3000, description="What the business does and what the bot must know"
    )
    rules: str = Field(default="", max_length=2000, description="What it must and must not do")


class ChatbotConfig(Contract):
    prompt: PromptSections = PromptSections()
    instructions: str = Field(
        default="", max_length=8000, description="Additional free-form instructions"
    )
    model: ModelSettings = ModelSettings()
    enabled_tools: tuple[ToolName, ...] = ()
    identity: IdentityPolicy = IdentityPolicy()

    @model_validator(mode="after")
    def has_some_text(self) -> Self:
        texts = (self.instructions, *self.prompt.model_dump().values())
        if not any(text.strip() for text in texts):
            raise ValueError("The prompt needs at least one section or instructions with text")
        return self

    @model_validator(mode="after")
    def tools_are_consistent(self) -> Self:
        if len(set(self.enabled_tools)) != len(self.enabled_tools):
            raise ValueError("enabled_tools contains duplicated tools")
        not_enabled = set(self.identity.tool_requirements) - set(self.enabled_tools)
        if not_enabled:
            raise ValueError(f"Identity requirements for tools not enabled: {sorted(not_enabled)}")
        return self
