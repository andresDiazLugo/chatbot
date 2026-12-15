import json

import httpx
import pytest
from pydantic import SecretStr

from app.chatbot.whatsapp.client import WhatsAppClient, WhatsAppSendError

TOKEN = SecretStr("test-token")


def client_answering(status: int, body: object, seen: list[httpx.Request]) -> WhatsAppClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return WhatsAppClient(http, "https://graph.example.test/v26.0", TOKEN)


async def test_text_is_sent_and_the_provider_id_returned() -> None:
    seen: list[httpx.Request] = []
    client = client_answering(200, {"messages": [{"id": "wamid.out"}]}, seen)

    provider_id = await client.send_text("111222333", "5491155550000", "¡Hola!")

    assert provider_id == "wamid.out"
    [request] = seen
    assert str(request.url) == "https://graph.example.test/v26.0/111222333/messages"
    assert request.headers["Authorization"] == "Bearer test-token"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp",
        "to": "5491155550000",
        "type": "text",
        "text": {"body": "¡Hola!"},
    }


async def test_error_response_raises_without_leaking_the_token() -> None:
    client = client_answering(400, {"error": {"message": "Invalid parameter"}}, [])

    with pytest.raises(WhatsAppSendError) as error:
        await client.send_text("111222333", "5491155550000", "x")

    assert "400" in str(error.value)
    assert "test-token" not in str(error.value)


async def test_unexpected_response_body_raises() -> None:
    client = client_answering(200, {"unexpected": True}, [])

    with pytest.raises(WhatsAppSendError):
        await client.send_text("111222333", "5491155550000", "x")
