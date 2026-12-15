"""Outbound messages through the WhatsApp Cloud API."""

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from app.chatbot.outbound import MessageSendError


class WhatsAppSendError(MessageSendError):
    code = "whatsapp_send_failed"


class _SentMessage(BaseModel):
    id: str


class _SendResponse(BaseModel):
    messages: list[_SentMessage]


class WhatsAppClient:
    """A ``MessageSender`` for WhatsApp. ``account_id`` is the phone number id."""

    def __init__(self, http: httpx.AsyncClient, graph_url: str, access_token: SecretStr) -> None:
        self._http = http
        self._graph_url = graph_url.rstrip("/")
        self._access_token = access_token

    async def send_text(self, account_id: str, to: str, text: str) -> str:
        try:
            response = await self._http.post(
                f"{self._graph_url}/{account_id}/messages",
                headers={"Authorization": f"Bearer {self._access_token.get_secret_value()}"},
                json={
                    "messaging_product": "whatsapp",
                    "to": to,
                    "type": "text",
                    "text": {"body": text},
                },
                timeout=10.0,
            )
        except httpx.HTTPError as error:
            raise WhatsAppSendError(f"WhatsApp request failed: {type(error).__name__}") from error

        if response.is_error:
            # The body explains the error and never contains our token.
            raise WhatsAppSendError(
                f"WhatsApp answered {response.status_code}: {response.text[:300]}"
            )
        try:
            return _SendResponse.model_validate_json(response.content).messages[0].id
        except (ValidationError, IndexError) as error:
            raise WhatsAppSendError("WhatsApp answered without a message id") from error
