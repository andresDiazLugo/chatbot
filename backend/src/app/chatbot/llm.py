"""The boundary between the conversation engine and a language model (ADR-0009).

The engine only sees these types. ``openai_model.OpenAIChatModel`` implements
``ChatModel`` for OpenAI; tests use a scripted fake.
"""

from typing import Literal, Protocol

from pydantic import Field, JsonValue

from app.shared.contracts import Contract
from app.shared.errors import AppError

# Micro-USD per million tokens (input, output), from OpenAI's December 2026 prices.
PRICES_MICRO_USD_PER_MILLION: dict[str, tuple[int, int]] = {
    "gpt-6-luna": (100_000, 500_000),
}


class ModelError(AppError):
    """The model could not answer: timeout, rate limit, provider error. No secrets inside."""

    code = "model_error"


class ToolCall(Contract):
    id: str
    name: str  # the full tool name, "<microapp>.<tool>"
    arguments: str  # raw JSON from the model; validated before any tool runs


class ModelMessage(Contract):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None


class ToolDefinition(Contract):
    name: str
    description: str
    parameters: dict[str, JsonValue]  # JSON schema of the tool input


class ModelRequest(Contract):
    model: str
    messages: tuple[ModelMessage, ...]
    tools: tuple[ToolDefinition, ...] = ()
    temperature: float | None = None
    max_output_tokens: int | None = None


class ModelResponse(Contract):
    text: str | None
    tool_calls: tuple[ToolCall, ...] = ()
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class ChatModel(Protocol):
    async def complete(self, request: ModelRequest) -> ModelResponse:
        """Raises ``ModelError`` when the provider fails or times out."""
        ...


def cost_micro_usd(model: str, input_tokens: int, output_tokens: int) -> int:
    """Cost of one call. Unknown models cost 0: tokens are still recorded."""
    prices = PRICES_MICRO_USD_PER_MILLION.get(model)
    if prices is None:
        return 0
    input_price, output_price = prices
    return (input_tokens * input_price + output_tokens * output_price) // 1_000_000
