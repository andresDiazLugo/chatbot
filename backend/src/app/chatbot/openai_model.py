"""``ChatModel`` for OpenAI's Chat Completions API (ADR-0009)."""

from typing import Any

import openai
from openai import AsyncOpenAI

from app.chatbot.llm import ModelError, ModelMessage, ModelRequest, ModelResponse, ToolCall

# OpenAI function names allow letters, digits, "_" and "-", but not ".".
_SEPARATOR = "__"


def _to_openai_name(name: str) -> str:
    return name.replace(".", _SEPARATOR)


def _from_openai_name(name: str) -> str:
    return name.replace(_SEPARATOR, ".", 1)


def _message(message: ModelMessage) -> dict[str, Any]:
    data: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        data["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": _to_openai_name(call.name), "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        data["tool_call_id"] = message.tool_call_id
    return data


class OpenAIChatModel:
    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def complete(self, request: ModelRequest) -> ModelResponse:
        arguments: dict[str, Any] = {
            "model": request.model,
            "messages": [_message(message) for message in request.messages],
        }
        if request.tools:
            arguments["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": _to_openai_name(tool.name),
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
        if request.temperature is not None:
            arguments["temperature"] = request.temperature
        if request.max_output_tokens is not None:
            arguments["max_completion_tokens"] = request.max_output_tokens

        try:
            completion = await self._client.chat.completions.create(**arguments)
        except openai.OpenAIError as error:
            # The SDK's messages never include the API key; keep only the error type.
            raise ModelError(f"OpenAI request failed: {type(error).__name__}") from error

        if not completion.choices:
            raise ModelError("OpenAI returned no choices")
        message = completion.choices[0].message
        tool_calls = tuple(
            ToolCall(
                id=call.id,
                name=_from_openai_name(call.function.name),
                arguments=call.function.arguments,
            )
            for call in message.tool_calls or []
            if call.type == "function"
        )
        usage = completion.usage
        return ModelResponse(
            text=message.content,
            tool_calls=tool_calls,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
        )
