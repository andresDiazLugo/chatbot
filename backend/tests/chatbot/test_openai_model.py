import json
from typing import Any

import httpx2 as httpx  # the HTTP client the OpenAI SDK uses
import pytest
from openai import AsyncOpenAI

from app.chatbot.llm import ModelError, ModelMessage, ModelRequest, ToolCall, ToolDefinition
from app.chatbot.openai_model import OpenAIChatModel

API_KEY = "sk-test-not-a-real-key"


def model_with(handler: Any) -> OpenAIChatModel:
    client = AsyncOpenAI(
        api_key=API_KEY,
        base_url="http://openai.test/v1",
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    return OpenAIChatModel(client)


def completion(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1,
        "model": "gpt-6-luna",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 49},
    }


REQUEST = ModelRequest(
    model="gpt-6-luna",
    messages=(
        ModelMessage(role="system", content="Be brief."),
        ModelMessage(role="user", content="Hola"),
        ModelMessage(
            role="assistant",
            tool_calls=(ToolCall(id="c1", name="echo.say", arguments='{"text":"x"}'),),
        ),
        ModelMessage(role="tool", tool_call_id="c1", content='{"echoed":"x"}'),
    ),
    tools=(ToolDefinition(name="echo.say", description="Repeat", parameters={"type": "object"}),),
    temperature=0.3,
    max_output_tokens=200,
)


async def test_request_is_sent_in_the_openai_format() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=completion({"role": "assistant", "content": "Hi"}))

    await model_with(handler).complete(REQUEST)

    [body] = sent
    assert body["model"] == "gpt-6-luna"
    assert body["temperature"] == 0.3
    assert body["max_completion_tokens"] == 200
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "tool"]
    assert body["messages"][2]["tool_calls"][0]["function"]["name"] == "echo__say"
    assert body["messages"][3]["tool_call_id"] == "c1"
    assert body["tools"][0]["function"]["name"] == "echo__say"  # dots are not allowed


async def test_text_answer_and_usage_are_returned() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=completion({"role": "assistant", "content": "Hi"}))

    response = await model_with(handler).complete(REQUEST)

    assert response.text == "Hi"
    assert response.tool_calls == ()
    assert (response.input_tokens, response.output_tokens) == (42, 7)


async def test_tool_calls_are_returned_with_their_full_names() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        call = {
            "id": "c9",
            "type": "function",
            "function": {"name": "echo__say", "arguments": '{"text":"hey"}'},
        }
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
        return httpx.Response(200, json=completion(message))

    response = await model_with(handler).complete(REQUEST)

    assert response.tool_calls == (ToolCall(id="c9", name="echo.say", arguments='{"text":"hey"}'),)


@pytest.mark.parametrize("status", [401, 429, 500])
async def test_provider_errors_become_model_errors_without_the_key(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "nope"}})

    with pytest.raises(ModelError) as error:
        await model_with(handler).complete(REQUEST)

    assert API_KEY not in str(error.value)


async def test_timeouts_become_model_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ModelError):
        await model_with(handler).complete(REQUEST)
