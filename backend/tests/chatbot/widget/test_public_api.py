"""The public web widget API: origins, visitors, limits, messages and page context."""

import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot import intake
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import AddWebChannel, ChannelType, CreateChatbot, UpdateWebChannel
from app.chatbot.intake import InboundMessage
from app.chatbot.responder import Reply, ReplyContext
from app.chatbot.widget.pages import PageRule
from app.chatbot.widget.router import UNAVAILABLE_TEXT, get_responder
from app.chatbot.widget.settings import DEFAULT_SETTINGS, parse_settings
from app.chatbot.widget.visitors import TOKEN_PREFIX, visitor_external_id
from app.config import Settings, get_settings
from app.main import create_app
from app.modules.contacts.models import ContactIdentity
from app.modules.executions.contract import ExecutionRoute
from app.shared.database import get_session
from tests.factories import create_workspace

pytestmark = pytest.mark.integration

ORIGIN = "https://shop.example.com"
OTHER = "https://evil.example.org"


class CountingResponder:
    def __init__(self) -> None:
        self.contexts: list[ReplyContext] = []

    async def respond(self, session: AsyncSession, context: ReplyContext) -> Reply:
        self.contexts.append(context)
        return Reply(text=f"answer {len(self.contexts)}", route=ExecutionRoute.GRAPH, model="m")


@pytest.fixture
def responder() -> CountingResponder:
    return CountingResponder()


@pytest.fixture
def settings_override() -> dict[str, Any]:
    return {}


@pytest.fixture
async def client(
    db_session: AsyncSession, responder: CountingResponder, settings_override: dict[str, Any]
) -> AsyncIterator[AsyncClient]:
    app = create_app()

    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    def _settings() -> Settings:
        return get_settings().model_copy(update=settings_override)

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_responder] = lambda: responder
    app.dependency_overrides[get_settings] = _settings
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client


class Site:
    def __init__(self, workspace_id: UUID, channel: chatbots.WebChannelInfo) -> None:
        self.workspace_id = workspace_id
        self.channel = channel
        self.key = channel.public_key


async def make_site(
    session: AsyncSession,
    slug: str,
    *,
    rules: tuple[PageRule, ...] = (),
    origins: tuple[str, ...] = (ORIGIN,),
) -> Site:
    workspace_id = (await create_workspace(session, slug)).workspace.id
    chatbot = await chatbots.create_chatbot(
        session,
        workspace_id,
        CreateChatbot(name="Bot", config=ChatbotConfig(instructions="Help customers.")),
    )
    channel = await chatbots.add_web_channel(
        session, workspace_id, chatbot.id, AddWebChannel(allowed_origins=origins)
    )
    if rules:
        await chatbots.replace_page_rules(session, workspace_id, channel.id, rules)
    return Site(workspace_id, channel)


async def new_visitor(client: AsyncClient, site: Site, origin: str = ORIGIN) -> str:
    response = await client.post(
        "/widget/v1/visitors", json={"key": site.key}, headers={"Origin": origin}
    )
    assert response.status_code == 201, response.text
    token: str = response.json()["token"]
    return token


async def say(
    client: AsyncClient,
    site: Site,
    token: str,
    text: str = "hola que hacen",
    client_id: str = "m1",
    page_url: str = "",
    origin: str = ORIGIN,
) -> Response:
    return await client.post(
        "/widget/v1/messages",
        json={
            "key": site.key,
            "text": text,
            "client_message_id": client_id,
            "page": {"url": page_url, "title": "t"},
        },
        headers={"Origin": origin, "Authorization": f"Bearer {token}"},
    )


# ------------------------------------------------------------------------ origin and CORS


async def test_allowed_origin_gets_config_with_cors(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    site = await make_site(db_session, "pa-origin")
    response = await client.get(
        "/widget/v1/config", params={"key": site.key}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "origin" in response.headers["vary"].lower()
    assert response.json()["behavior"]["activation"] == "ALWAYS"


@pytest.mark.parametrize("origin", [OTHER, "https://shop.example.com.evil.test", None])
async def test_other_or_missing_origin_is_refused_without_cors(
    client: AsyncClient, db_session: AsyncSession, origin: str | None
) -> None:
    site = await make_site(db_session, "pa-refused")
    headers = {} if origin is None else {"Origin": origin}
    for method, path in (("GET", "/widget/v1/config"), ("GET", "/widget/v1/messages")):
        response = await client.request(method, path, params={"key": site.key}, headers=headers)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "origin_not_allowed"
        assert "access-control-allow-origin" not in response.headers
    response = await client.post("/widget/v1/visitors", json={"key": site.key}, headers=headers)
    assert response.status_code == 403


async def test_preflight_from_a_tenant_origin_is_answered_even_if_not_in_web_origins(
    client: AsyncClient,
) -> None:
    response = await client.options(
        "/widget/v1/messages",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


async def test_dashboard_cors_is_unchanged(client: AsyncClient) -> None:
    response = await client.options(
        "/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


async def test_unknown_and_disabled_key_are_404(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    unknown = await client.get(
        "/widget/v1/config", params={"key": "pk_nope"}, headers={"Origin": ORIGIN}
    )
    assert unknown.status_code == 404
    site = await make_site(db_session, "pa-disabled")
    await chatbots.disable_channel(db_session, site.workspace_id, site.channel.id)
    disabled = await client.get(
        "/widget/v1/config", params={"key": site.key}, headers={"Origin": ORIGIN}
    )
    assert disabled.status_code == 404


# -------------------------------------------------------------------------------- config


async def test_config_has_no_context_and_no_cap(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rule = PageRule(
        name="Services",
        url_pattern="/services",
        context="SECRET internal notes",
        greeting="Looking at services?",
        suggested_questions=("Prices?",),
    )
    site = await make_site(db_session, "pa-config", rules=(rule,))

    response = await client.get(
        "/widget/v1/config", params={"key": site.key}, headers={"Origin": ORIGIN}
    )

    body = response.json()
    assert body["page_rules"] == [
        {
            "url_pattern": "/services",
            "enabled": True,
            "triggers": [],
            "greeting": "Looking at services?",
            "suggested_questions": ["Prices?"],
        }
    ]
    assert "SECRET" not in response.text
    assert "daily_message_cap" not in response.text
    cached = await client.get(
        "/widget/v1/config",
        params={"key": site.key},
        headers={"Origin": ORIGIN, "If-None-Match": response.headers["etag"]},
    )
    assert cached.status_code == 304


# ----------------------------------------------------------------------------- visitors


async def test_visitor_token_is_stored_only_hashed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    site = await make_site(db_session, "pa-hash")
    token = await new_visitor(client, site)

    assert token.startswith(TOKEN_PREFIX)
    external_ids = list(
        await db_session.scalars(
            select(ContactIdentity.external_id).where(
                ContactIdentity.workspace_id == site.workspace_id
            )
        )
    )
    assert external_ids == [visitor_external_id(site.channel.id, token)]
    assert token not in external_ids[0]


async def test_token_from_channel_a_is_rejected_on_channel_b_same_workspace(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    site_a = await make_site(db_session, "pa-bind")
    chatbot_id = site_a.channel.chatbot_id
    channel_b = await chatbots.add_web_channel(
        db_session, site_a.workspace_id, chatbot_id, AddWebChannel(allowed_origins=(ORIGIN,))
    )
    site_b = Site(site_a.workspace_id, channel_b)
    token = await new_visitor(client, site_a)

    assert (await say(client, site_a, token)).status_code == 200
    rejected = await say(client, site_b, token)
    assert rejected.status_code == 401
    assert rejected.json()["error"]["code"] == "invalid_visitor"


@pytest.mark.parametrize(
    "auth", [None, "Bearer", "Bearer nope", "Bearer mhv_" + "a" * 43, "Basic x"]
)
async def test_bad_or_unknown_token_is_401(
    client: AsyncClient, db_session: AsyncSession, auth: str | None
) -> None:
    site = await make_site(db_session, "pa-badtoken")
    headers = {"Origin": ORIGIN, **({} if auth is None else {"Authorization": auth})}
    for method in ("GET", "POST"):
        response = await client.request(
            method,
            "/widget/v1/messages",
            params={"key": site.key} if method == "GET" else None,
            json={"key": site.key, "text": "hi", "client_message_id": "x"}
            if method == "POST"
            else None,
            headers=headers,
        )
        assert response.status_code == 401


async def test_visitor_cannot_read_another_visitors_messages(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    site = await make_site(db_session, "pa-private")
    alice, bob = await new_visitor(client, site), await new_visitor(client, site)
    await say(client, site, alice, text="my secret order")

    mine = await client.get(
        "/widget/v1/messages",
        params={"key": site.key},
        headers={"Origin": ORIGIN, "Authorization": f"Bearer {alice}"},
    )
    theirs = await client.get(
        "/widget/v1/messages",
        params={"key": site.key},
        headers={"Origin": ORIGIN, "Authorization": f"Bearer {bob}"},
    )
    assert next(m["text"] for m in mine.json()["messages"]) == "my secret order"
    assert [m["role"] for m in mine.json()["messages"]] == ["visitor", "bot"]
    assert theirs.json() == {"messages": []}


# ---------------------------------------------------------------------------- messages


async def test_message_is_answered_and_stored(
    client: AsyncClient, db_session: AsyncSession, responder: CountingResponder
) -> None:
    site = await make_site(db_session, "pa-msg")
    token = await new_visitor(client, site)

    response = await say(client, site, token)

    assert response.status_code == 200
    assert response.json()["message"]["text"] == "answer 1"
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert responder.contexts[0].channel is ChannelType.WEB_WIDGET


async def test_duplicate_client_message_id_returns_stored_reply_without_second_model_call(
    client: AsyncClient, db_session: AsyncSession, responder: CountingResponder
) -> None:
    site = await make_site(db_session, "pa-dup")
    token = await new_visitor(client, site)

    first = await say(client, site, token, client_id="same")
    second = await say(client, site, token, client_id="same")

    assert second.status_code == 200
    assert second.json() == first.json()
    assert len(responder.contexts) == 1


async def test_same_client_message_id_from_two_visitors_are_independent(
    client: AsyncClient, db_session: AsyncSession, responder: CountingResponder
) -> None:
    site = await make_site(db_session, "pa-dup2")
    alice, bob = await new_visitor(client, site), await new_visitor(client, site)

    assert (await say(client, site, alice, client_id="same")).status_code == 200
    assert (await say(client, site, bob, client_id="same")).status_code == 200
    assert len(responder.contexts) == 2


async def test_message_still_being_answered_is_409(
    client: AsyncClient, db_session: AsyncSession, responder: CountingResponder
) -> None:
    site = await make_site(db_session, "pa-409")
    token = await new_visitor(client, site)
    external_id = visitor_external_id(site.channel.id, token)
    await intake.receive(
        db_session,
        InboundMessage(
            channel_type=ChannelType.WEB_WIDGET,
            account_id=site.key,
            sender_id=external_id,
            sender_name="",
            provider_message_id=f"{external_id}:slow",
            text="hola",
        ),
    )

    response = await say(client, site, token, client_id="slow")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "in_progress"
    assert responder.contexts == []


@pytest.mark.parametrize("text", ["", "   ", "x" * 1001, "a\x00b", "a\udcffb"])
async def test_invalid_text_is_422_never_500(
    client: AsyncClient, db_session: AsyncSession, text: str
) -> None:
    site = await make_site(db_session, "pa-text")
    token = await new_visitor(client, site)
    body = json.dumps({"key": site.key, "text": text, "client_message_id": "m"}).encode(
        "utf-8", errors="surrogatepass"
    )
    response = await client.post(
        "/widget/v1/messages",
        content=body,
        headers={
            "Origin": ORIGIN,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] in {"invalid_message", "invalid_request"}


async def test_oversized_body_is_413(client: AsyncClient, db_session: AsyncSession) -> None:
    site = await make_site(db_session, "pa-big")
    token = await new_visitor(client, site)
    response = await client.post(
        "/widget/v1/messages",
        content=b'{"key": "' + b"a" * 20000 + b'"}',
        headers={"Origin": ORIGIN, "Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 413


# ----------------------------------------------------------------------------- limits


@pytest.mark.parametrize("settings_override", [{"widget_visitor_per_minute": 2}])
async def test_visitor_rate_limit_answers_429_with_retry_after(
    client: AsyncClient, db_session: AsyncSession, responder: CountingResponder
) -> None:
    site = await make_site(db_session, "pa-rate")
    token = await new_visitor(client, site)

    statuses = [(await say(client, site, token, client_id=f"m{i}")).status_code for i in range(4)]

    assert statuses == [200, 200, 429, 429]
    limited = await say(client, site, token, client_id="m9")
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.headers["access-control-allow-origin"] == ORIGIN
    assert len(responder.contexts) == 2


@pytest.mark.parametrize("settings_override", [{"widget_new_visitors_per_ip_per_hour": 2}])
async def test_visitor_creation_limit_is_stricter(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    site = await make_site(db_session, "pa-newvisitors")
    statuses = []
    for _ in range(4):
        response = await client.post(
            "/widget/v1/visitors", json={"key": site.key}, headers={"Origin": ORIGIN}
        )
        statuses.append(response.status_code)
    assert statuses == [201, 201, 429, 429]


async def test_daily_cap_stops_the_model_call(
    client: AsyncClient, db_session: AsyncSession, responder: CountingResponder
) -> None:
    site = await make_site(db_session, "pa-cap")
    settings = parse_settings(
        {**DEFAULT_SETTINGS.model_dump(mode="json"), "behavior": {"daily_message_cap": 1}}
    )
    await chatbots.update_web_channel(
        db_session, site.workspace_id, site.channel.id, UpdateWebChannel(settings=settings)
    )
    token = await new_visitor(client, site)

    first = await say(client, site, token, client_id="a")
    second = await say(client, site, token, client_id="b")

    assert first.json()["message"]["text"] == "answer 1"
    assert second.status_code == 200
    assert second.json()["message"]["text"] == UNAVAILABLE_TEXT
    assert len(responder.contexts) == 1


# ---------------------------------------------------------------------- page context


async def test_page_rule_context_reaches_the_responder_and_foreign_pages_do_not(
    client: AsyncClient, db_session: AsyncSession, responder: CountingResponder
) -> None:
    rule = PageRule(name="Services", url_pattern="/services", context="We sell haircuts.")
    site = await make_site(db_session, "pa-ctx", rules=(rule,))
    token = await new_visitor(client, site)

    await say(client, site, token, client_id="a", page_url=f"{ORIGIN}/services?x=1")
    await say(client, site, token, client_id="b", page_url=f"{OTHER}/services")
    await say(client, site, token, client_id="c", page_url=f"{ORIGIN}/other")
    await say(
        client, site, token, client_id="d", page_url="https://shop.example.com.evil.test/services"
    )

    assert [c.page_context for c in responder.contexts] == ["We sell haircuts.", None, None, None]


# -------------------------------------------------------------------------------- script


async def test_widget_js_is_served_and_404_when_not_built(
    client: AsyncClient, tmp_path: Path, settings_override: dict[str, Any]
) -> None:
    settings_override["widget_dist_dir"] = tmp_path
    missing = await client.get("/widget/v1/widget.js")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "widget_not_built"

    (tmp_path / "widget.js").write_text("console.log('hi')")
    served = await client.get("/widget/v1/widget.js")
    assert served.status_code == 200
    assert served.text == "console.log('hi')"
    assert served.headers["content-type"].startswith("text/javascript")
    assert served.headers["cross-origin-resource-policy"] == "cross-origin"


# ----------------------------------------------------------------------------- secrets


async def test_no_token_or_page_context_in_logs(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    rule = PageRule(name="S", url_pattern="/services", context="CONFIDENTIAL-CONTEXT")
    site = await make_site(db_session, "pa-logs", rules=(rule,))
    with caplog.at_level(logging.DEBUG):
        token = await new_visitor(client, site)
        await say(client, site, token, page_url=f"{ORIGIN}/services")
    assert token not in caplog.text
    assert "CONFIDENTIAL-CONTEXT" not in caplog.text


# -------------------------------------------------------------- verifier findings (B1, A1)


@pytest.mark.parametrize("path", ["/widget/v1/config", "/widget/v1/messages"])
async def test_nul_in_key_query_is_404_never_500(client: AsyncClient, path: str) -> None:
    response = await client.get(path, params={"key": "pk\x00x"}, headers={"Origin": ORIGIN})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "channel_not_found"


@pytest.mark.parametrize("path", ["/widget/v1/visitors", "/widget/v1/messages"])
async def test_nul_in_key_body_is_404_never_500(client: AsyncClient, path: str) -> None:
    response = await client.post(
        path,
        json={"key": "pk\x00x", "text": "hi", "client_message_id": "m"},
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 404


async def test_oversized_or_missing_key_is_404(client: AsyncClient) -> None:
    for params in ({"key": "p" * 101}, {}):
        response = await client.get("/widget/v1/config", params=params, headers={"Origin": ORIGIN})
        assert response.status_code == 404


@pytest.mark.parametrize("settings_override", [{"widget_ip_per_minute": 3}])
async def test_reads_are_rate_limited_per_ip(client: AsyncClient, db_session: AsyncSession) -> None:
    site = await make_site(db_session, "pa-readrate")
    token = await new_visitor(client, site)  # one hit on the IP bucket
    statuses = [
        (
            await client.get(
                "/widget/v1/config", params={"key": site.key}, headers={"Origin": ORIGIN}
            )
        ).status_code
        for _ in range(4)
    ]
    assert statuses == [200, 200, 429, 429]
    history = await client.get(
        "/widget/v1/messages",
        params={"key": site.key},
        headers={"Origin": ORIGIN, "Authorization": f"Bearer {token}"},
    )
    assert history.status_code == 429
    assert int(history.headers["retry-after"]) >= 1
