import hashlib
import hmac
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.main import create_app
from tests.chatbot.whatsapp import payloads

APP_SECRET = "test-app-secret"  # noqa: S105  (test value)
VERIFY_TOKEN = "test-verify-token"  # noqa: S105  (test value)


def settings(configured: bool = True) -> Settings:
    base = get_settings()
    if not configured:
        return base.model_copy(update={"whatsapp_app_secret": None, "whatsapp_verify_token": None})
    return base.model_copy(
        update={
            "whatsapp_app_secret": SecretStr(APP_SECRET),
            "whatsapp_verify_token": SecretStr(VERIFY_TOKEN),
        }
    )


async def make_client(configured: bool = True) -> AsyncClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings(configured)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with await make_client() as http:
        yield http


def signed(body: bytes) -> dict[str, str]:
    digest = hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": f"sha256={digest}", "Content-Type": "application/json"}


def verification(token: str) -> dict[str, str]:
    return {"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "1158201444"}


async def test_subscription_with_the_right_token_echoes_the_challenge(
    client: AsyncClient,
) -> None:
    response = await client.get("/webhooks/whatsapp", params=verification(VERIFY_TOKEN))

    assert response.status_code == 200
    assert response.text == "1158201444"


async def test_subscription_with_a_wrong_token_is_refused(client: AsyncClient) -> None:
    response = await client.get("/webhooks/whatsapp", params=verification("guess"))

    assert response.status_code == 403


async def test_unsigned_or_badly_signed_delivery_is_refused(client: AsyncClient) -> None:
    body = payloads.as_bytes(payloads.text_message())

    unsigned = await client.post("/webhooks/whatsapp", content=body)
    forged = await client.post(
        "/webhooks/whatsapp",
        content=body,
        headers={"X-Hub-Signature-256": "sha256=" + "0" * 64},
    )

    assert unsigned.status_code == 401
    assert forged.status_code == 401


async def test_signed_but_malformed_delivery_is_rejected(client: AsyncClient) -> None:
    body = b'{"object": "whatsapp_business_account", "entry": "x"}'

    response = await client.post("/webhooks/whatsapp", content=body, headers=signed(body))

    assert response.status_code == 400


async def test_webhook_is_unavailable_until_configured() -> None:
    async with await make_client(configured=False) as http:
        get = await http.get("/webhooks/whatsapp", params=verification(VERIFY_TOKEN))
        post = await http.post("/webhooks/whatsapp", content=b"{}")

    assert get.status_code == 503
    assert post.status_code == 503


@pytest.mark.integration
async def test_status_updates_and_unknown_numbers_are_acknowledged(client: AsyncClient) -> None:
    for payload in (payloads.status_update(), payloads.text_message(phone_number_id="999")):
        body = payloads.as_bytes(payload)

        response = await client.post("/webhooks/whatsapp", content=body, headers=signed(body))

        assert response.status_code == 200
