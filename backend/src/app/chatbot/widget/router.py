"""Public API of the embeddable web chat. No login: a public key plus an allowed origin.

Every endpoint resolves the channel from the key and checks that the request comes from
one of the channel's allowed origins. That stops other sites from using a tenant's chat in
a browser; it cannot stop a script that fakes the header, so the limits below are the real
protection against abuse and cost.
"""

import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot import intake
from app.chatbot.contract import ChannelType, ResolvedWebChannel
from app.chatbot.intake import InboundMessage
from app.chatbot.request_body import json_body
from app.chatbot.responder import PlaceholderResponder, Reply, ReplyContext, Responder
from app.chatbot.router import DeterministicResponder
from app.chatbot.widget.http import (
    PREFIX,
    WidgetHttpError,
    json_response,
    preflight,
    read_json,
)
from app.chatbot.widget.origin import normalize_origin
from app.chatbot.widget.pages import match_page_rule
from app.chatbot.widget.visitors import is_visitor_token, new_visitor_token, visitor_external_id
from app.config import Settings, get_settings
from app.modules.contacts import contract as contacts
from app.modules.conversations import contract as conversations
from app.modules.executions.contract import ExecutionRoute
from app.modules.identity.contract import is_storable_text
from app.shared.database import get_session
from app.shared.http import client_ip
from app.shared.ratelimit import hit

router = APIRouter(prefix=PREFIX, tags=["widget"])

MAX_KEY_CHARS = 100
MAX_MESSAGE_CHARS = 1000
MAX_PAGE_URL_CHARS = 500
HISTORY_LIMIT = 50
UNAVAILABLE_TEXT = "The chat is not available right now. Please try again later."
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_responder(request: Request) -> Responder:
    supervisor: Responder | None = getattr(request.app.state, "supervisor", None)
    return DeterministicResponder(fallback=supervisor or PlaceholderResponder())


class VisitorRequest(BaseModel):
    key: str


class PagePayload(BaseModel):
    url: str = ""
    title: str = ""


class MessageRequest(BaseModel):
    key: str
    text: str
    client_message_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    page: PagePayload = PagePayload()


class _FixedResponder:
    """Answers without a model: the channel's daily cap is spent."""

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        return Reply(text=UNAVAILABLE_TEXT, route=ExecutionRoute.DETERMINISTIC)


# ------------------------------------------------------------------------------ helpers


async def _channel(
    session: AsyncSession, request: Request, key: str
) -> tuple[ResolvedWebChannel, str]:
    """The channel behind ``key`` and the verified origin of the request."""
    if not key or len(key) > MAX_KEY_CHARS or not is_storable_text(key):
        raise WidgetHttpError(404, "channel_not_found", "This chat is not available")
    channel = await chatbots.resolve_web_channel(session, key)
    if channel is None:
        raise WidgetHttpError(404, "channel_not_found", "This chat is not available")
    origin = normalize_origin(request.headers.get("origin", ""))
    if origin is None or origin not in channel.allowed_origins:
        raise WidgetHttpError(403, "origin_not_allowed", "This site cannot use this chat")
    return channel, origin


async def _limit(
    session: AsyncSession, origin: str | None, key: str, *, limit: int, window_seconds: int
) -> None:
    """Count the attempt, keep the count even if the request is refused, and refuse above."""
    decision = await hit(session, key, limit=limit, window_seconds=window_seconds)
    await session.commit()
    if not decision.allowed:
        raise WidgetHttpError(
            429,
            "rate_limited",
            "Too many requests, please wait a moment",
            origin=origin,
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )


async def _ip_limit(session: AsyncSession, request: Request, settings: Settings) -> str:
    """The first thing every endpoint does, before any lookup: one count per client IP."""
    ip = client_ip(request, settings) or "unknown"
    await _limit(
        session, None, f"widget:ip:{ip}", limit=settings.widget_ip_per_minute, window_seconds=60
    )
    return ip


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


async def _visitor(
    session: AsyncSession, channel: ResolvedWebChannel, origin: str, authorization: str | None
) -> str:
    """The visitor's external id, if the bearer token belongs to a visitor of this channel."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not is_visitor_token(token):
        raise WidgetHttpError(401, "invalid_visitor", "Start a new conversation", origin=origin)
    external_id = visitor_external_id(channel.channel_id, token)
    contact = await contacts.find_contact(
        session, channel.workspace_id, contacts.ContactChannel.WEB_WIDGET, external_id
    )
    if contact is None:
        raise WidgetHttpError(401, "invalid_visitor", "Start a new conversation", origin=origin)
    return external_id


def _public_message(message: conversations.MessageInfo) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "role": "visitor" if message.direction is conversations.Direction.INBOUND else "bot",
        "text": message.content.text,
        "created_at": message.created_at.isoformat(),
    }


def _json(model: BaseModel) -> Any:
    return json.loads(model.model_dump_json())


# --------------------------------------------------------------------------- endpoints


@router.options("/{path:path}", include_in_schema=False)
async def options(request: Request) -> Response:
    return preflight(request)


@router.get("/widget.js", include_in_schema=False)
async def script(settings: SettingsDep) -> Response:
    bundle = settings.widget_dist_dir / "widget.js"
    if not bundle.is_file():
        raise WidgetHttpError(404, "widget_not_built", "The widget script has not been built")
    return FileResponse(
        bundle,
        media_type="text/javascript",
        headers={
            "Cache-Control": "public, max-age=3600",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/config")
async def config(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    key: Annotated[str, Query()] = "",
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """The look and behavior, and per page the triggers and texts. Never the page context."""
    await _ip_limit(session, request, settings)
    channel, origin = await _channel(session, request, key)
    rules = await chatbots.list_page_rules(session, channel.workspace_id, channel.channel_id)
    body = {
        "appearance": _json(channel.settings.appearance),
        "behavior": {
            "activation": channel.settings.behavior.activation,
            "triggers": [_json(trigger) for trigger in channel.settings.behavior.triggers],
        },
        "page_rules": [
            {
                "url_pattern": rule.url_pattern,
                "enabled": rule.enabled,
                "triggers": [_json(trigger) for trigger in rule.triggers],
                "greeting": rule.greeting,
                "suggested_questions": list(rule.suggested_questions),
            }
            for rule in rules
        ],
    }
    etag = '"' + sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32] + '"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=60"}
    if if_none_match == etag:
        return Response(
            status_code=304,
            headers={**headers, "Vary": "Origin", "Access-Control-Allow-Origin": origin},
        )
    return json_response(body, origin, headers=headers)


@router.post("/visitors", openapi_extra=json_body(VisitorRequest))
async def create_visitor(request: Request, session: SessionDep, settings: SettingsDep) -> Response:
    """A new anonymous visitor. The token is shown once and kept by the script."""
    body = await read_json(request, VisitorRequest)
    ip = await _ip_limit(session, request, settings)
    channel, origin = await _channel(session, request, body.key)
    await _limit(
        session,
        origin,
        f"widget:newvisitor:ip:{ip}",
        limit=settings.widget_new_visitors_per_ip_per_hour,
        window_seconds=3600,
    )
    await _limit(
        session,
        origin,
        f"widget:newvisitor:channel:{channel.channel_id}:{_today()}",
        limit=settings.widget_new_visitors_per_channel_per_day,
        window_seconds=86400,
    )
    token = new_visitor_token()
    await contacts.find_or_create_contact(
        session,
        channel.workspace_id,
        contacts.FindOrCreateContact(
            channel=contacts.ContactChannel.WEB_WIDGET,
            external_id=visitor_external_id(channel.channel_id, token),
            identity_level=contacts.IdentityLevel.ANONYMOUS,
        ),
    )
    await session.commit()
    return json_response(
        {"token": token}, origin, status=201, headers={"Cache-Control": "no-store"}
    )


@router.get("/messages")
async def history(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    key: Annotated[str, Query()] = "",
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    """The visitor's own conversation, so the chat survives a page load."""
    await _ip_limit(session, request, settings)
    channel, origin = await _channel(session, request, key)
    external_id = await _visitor(session, channel, origin, authorization)
    conversation_id = await conversations.find_open_conversation(
        session, channel.workspace_id, channel.channel_id, external_id
    )
    messages = (
        []
        if conversation_id is None
        else await conversations.list_recent_messages(
            session, channel.workspace_id, conversation_id, HISTORY_LIMIT
        )
    )
    return json_response(
        {"messages": [_public_message(m) for m in messages]},
        origin,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/messages", openapi_extra=json_body(MessageRequest))
async def send_message(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    responder: Annotated[Responder, Depends(get_responder)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    body = await read_json(request, MessageRequest)
    await _ip_limit(session, request, settings)
    channel, origin = await _channel(session, request, body.key)
    external_id = await _visitor(session, channel, origin, authorization)
    text = body.text.strip()
    if not text or len(text) > MAX_MESSAGE_CHARS or not is_storable_text(text):
        raise WidgetHttpError(
            422,
            "invalid_message",
            f"A message has 1 to {MAX_MESSAGE_CHARS} characters",
            origin=origin,
        )
    await _limit(
        session,
        origin,
        f"widget:visitor:{external_id}",
        limit=settings.widget_visitor_per_minute,
        window_seconds=60,
    )

    provider_id = f"{external_id}:{body.client_message_id}"
    earlier = await conversations.find_reply_to(
        session, channel.workspace_id, channel.channel_id, provider_id
    )
    if earlier.found:
        return _answer_to_retry(earlier, origin)

    decision = await hit(
        session,
        f"widget:cap:{channel.channel_id}:{_today()}",
        limit=channel.settings.behavior.daily_message_cap,
        window_seconds=86400,
    )
    await session.commit()

    pending = await intake.receive(
        session,
        InboundMessage(
            channel_type=ChannelType.WEB_WIDGET,
            account_id=channel.public_key,
            sender_id=external_id,
            sender_name="",
            provider_message_id=provider_id,
            text=text,
            page_context=await _page_context(session, channel, body.page),
        ),
    )
    if pending is None:  # a concurrent retry stored it first
        await session.rollback()
        return _answer_to_retry(
            await conversations.find_reply_to(
                session, channel.workspace_id, channel.channel_id, provider_id
            ),
            origin,
        )
    reply = await intake.reply_inline(
        session,
        pending,
        responder if decision.allowed else _FixedResponder(),
        timeout_seconds=settings.widget_reply_timeout_seconds,
    )
    return json_response(
        {"message": None if reply is None else _public_message(reply)},
        origin,
        headers={"Cache-Control": "no-store"},
    )


def _answer_to_retry(earlier: conversations.ReplyLookup, origin: str) -> Response:
    if earlier.reply is None:
        raise WidgetHttpError(
            409, "in_progress", "This message is still being answered", origin=origin
        )
    return json_response(
        {"message": _public_message(earlier.reply)}, origin, headers={"Cache-Control": "no-store"}
    )


async def _page_context(
    session: AsyncSession, channel: ResolvedWebChannel, page: PagePayload
) -> str | None:
    """The context of the rule matching the visitor's page. The browser names the page, so
    a URL of another site, or too long a one, matches nothing."""
    if not page.url or len(page.url) > MAX_PAGE_URL_CHARS:
        return None
    rules = await chatbots.list_page_rules(session, channel.workspace_id, channel.channel_id)
    rule = match_page_rule(rules, page.url, channel.allowed_origins)
    if rule is None or not rule.enabled or not rule.context:
        return None
    return str(rule.context)
