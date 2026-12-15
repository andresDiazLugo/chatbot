"""WhatsApp Cloud API webhook.

GET answers Meta's subscription check. POST receives messages: it verifies the
signature, stores each text message, answers 200, and replies in a background task so
Meta gets its acknowledgement quickly. Durable jobs replace the background task in MVP
step 2; until then a crash between storing and replying leaves the message unanswered.
"""

import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import intake
from app.chatbot.contract import ChannelType
from app.chatbot.intake import InboundMessage, PendingReply
from app.chatbot.outbound import MessageSender, MessageSendError
from app.chatbot.responder import PlaceholderResponder, Responder
from app.chatbot.router import DeterministicResponder
from app.chatbot.whatsapp.client import WhatsAppClient
from app.chatbot.whatsapp.payloads import WebhookPayload
from app.chatbot.whatsapp.signature import is_valid_signature
from app.config import Settings, get_settings
from app.shared.database import get_session, get_session_factory

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])

SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_responder(request: Request) -> Responder:
    # The agent path uses the supervisor, or a placeholder when no model is configured.
    supervisor: Responder | None = getattr(request.app.state, "supervisor", None)
    return DeterministicResponder(fallback=supervisor or PlaceholderResponder())


def _not_configured() -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "WhatsApp is not configured")


@router.get("", response_class=PlainTextResponse)
async def verify_subscription(
    settings: SettingsDep,
    mode: Annotated[str, Query(alias="hub.mode")],
    token: Annotated[str, Query(alias="hub.verify_token")],
    challenge: Annotated[str, Query(alias="hub.challenge", max_length=100)],
) -> str:
    if settings.whatsapp_verify_token is None:
        raise _not_configured()
    expected = settings.whatsapp_verify_token.get_secret_value()
    if mode != "subscribe" or token != expected:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification failed")
    return challenge


@router.post("", status_code=status.HTTP_200_OK)
async def receive_messages(
    request: Request,
    settings: SettingsDep,
    session: Annotated[AsyncSession, Depends(get_session)],
    responder: Annotated[Responder, Depends(get_responder)],
    background: BackgroundTasks,
) -> dict[str, str]:
    if settings.whatsapp_app_secret is None:
        raise _not_configured()
    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    if not is_valid_signature(body, signature, settings.whatsapp_app_secret.get_secret_value()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")

    try:
        payload = WebhookPayload.model_validate_json(body)
    except ValidationError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unexpected payload") from error

    pending: list[PendingReply] = []
    for message in payload.text_messages():
        received = await intake.receive(
            session,
            InboundMessage(
                channel_type=ChannelType.WHATSAPP,
                account_id=message.phone_number_id,
                sender_id=message.sender_id,
                sender_name=message.sender_name,
                provider_message_id=message.message_id,
                text=message.text,
            ),
        )
        if received is not None:
            pending.append(received)
    await session.commit()

    for reply in pending:
        background.add_task(_reply, reply, responder, settings)
    return {"status": "received"}


async def _reply(pending: PendingReply, responder: Responder, settings: Settings) -> None:
    if settings.whatsapp_access_token is None:
        logger.error("Cannot reply on WhatsApp: WHATSAPP_ACCESS_TOKEN is not set")
        return
    async with httpx.AsyncClient() as http, get_session_factory()() as session:
        sender: MessageSender = WhatsAppClient(
            http, str(settings.whatsapp_graph_url), settings.whatsapp_access_token
        )
        try:
            await intake.deliver_reply(session, pending, responder, sender)
        except MessageSendError as error:
            # Already recorded as FAILED; ids only, never message content or tokens.
            logger.warning(
                "WhatsApp reply failed for conversation %s: %s",
                pending.conversation_id,
                error.message,
            )
