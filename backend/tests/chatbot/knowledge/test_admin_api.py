"""The knowledge admin API: who may use it, the analysis stream, review, and what it hides."""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import AddWebChannel, CreateChatbot
from app.chatbot.knowledge import search as knowledge_search
from app.chatbot.knowledge.analysis import AnalysisDeps
from app.chatbot.knowledge.models import KnowledgeChunk, KnowledgeSource, SourceStatus
from app.chatbot.knowledge.router import analysis_deps, analysis_sessions
from app.config import Settings, get_settings
from app.main import create_app
from app.modules.identity import contract as identity
from app.modules.identity.contract import (
    AuthenticatedUser,
    CreateUser,
    NotAuthenticatedError,
    current_user,
)
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole
from app.modules.workspaces.models import WorkspaceMember
from app.shared.database import get_session
from tests.factories import create_workspace
from tests.fakes.knowledge import FILLER, PAGE, Fetch, Model, add_source, chunks_json, sessions

pytestmark = pytest.mark.integration

ORIGIN = "https://shop.example.com"
URL = f"{ORIGIN}/prices"
ONE_SECTION = f"<html><head><title>Shop</title></head><body><p>{FILLER}</p></body></html>"


class Harness:
    """What the next requests run as and against."""

    def __init__(self, session: AsyncSession) -> None:
        self.user: AuthenticatedUser | None = None
        self.fetch = Fetch(ONE_SECTION)
        self.model: Model = Model(fallback=chunks_json(("Hours", "Open Monday to Friday.")))
        self.settings: Settings = get_settings()
        self.sessions_closed = asyncio.Event()  # an analysis finished using its own session
        self.commits = 0
        self.commits_when_analysis_began: int | None = None
        real_commit = session.commit

        async def counting() -> None:
            self.commits += 1
            await real_commit()

        session.commit = counting  # type: ignore[method-assign]
        self.sessions: Callable[[], AbstractAsyncContextManager[AsyncSession]] = self._watched(
            sessions(session)
        )

    def _watched(
        self, factory: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    ) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
        @asynccontextmanager
        async def watching() -> AsyncIterator[AsyncSession]:
            if self.commits_when_analysis_began is None:
                self.commits_when_analysis_began = self.commits
            async with factory() as session:
                yield session
            self.sessions_closed.set()

        return watching

    def deps(self) -> AnalysisDeps:
        return AnalysisDeps(
            fetch=self.fetch,
            model=self.model,
            model_name="gpt-6-luna",
            settings=self.settings,
        )


@pytest.fixture
def harness(db_session: AsyncSession) -> Harness:
    return Harness(db_session)


@pytest.fixture
def app(db_session: AsyncSession, harness: Harness) -> Any:
    application = create_app()

    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _user() -> AuthenticatedUser:
        if harness.user is None:
            raise NotAuthenticatedError("Authentication required")
        return harness.user

    application.dependency_overrides[get_session] = _session
    application.dependency_overrides[current_user] = _user
    application.dependency_overrides[analysis_deps] = harness.deps
    application.dependency_overrides[analysis_sessions] = lambda: harness.sessions
    return application


@pytest.fixture
async def client(app: Any) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client


async def member(
    session: AsyncSession,
    workspace_id: UUID,
    role: WorkspaceRole,
    status: MemberStatus = MemberStatus.ACTIVE,
) -> AuthenticatedUser:
    user = await identity.create_user(
        session, CreateUser(display_name=role.value, locale="es-AR", timezone="UTC")
    )
    session.add(
        WorkspaceMember(workspace_id=workspace_id, user_id=user.id, role=role, status=status)
    )
    await session.flush()
    return AuthenticatedUser(user_id=user.id, session_id=uuid4())


class Setup:
    def __init__(self, workspace_id: UUID, chatbot_id: UUID, owner: AuthenticatedUser) -> None:
        self.workspace_id = workspace_id
        self.chatbot_id = chatbot_id
        self.owner = owner

    def url(self, suffix: str = "", chatbot_id: UUID | None = None) -> str:
        bot = chatbot_id or self.chatbot_id
        return f"/workspaces/{self.workspace_id}/chatbots/{bot}/knowledge{suffix}"


async def make_setup(session: AsyncSession, slug: str) -> Setup:
    created = await create_workspace(session, slug)
    chatbot = await chatbots.create_chatbot(
        session,
        created.workspace.id,
        CreateChatbot(name="Bot", config=ChatbotConfig(instructions="Help customers.")),
    )
    await chatbots.add_web_channel(
        session, created.workspace.id, chatbot.id, AddWebChannel(allowed_origins=(ORIGIN,))
    )
    owner = AuthenticatedUser(user_id=created.owner_user_id, session_id=uuid4())
    return Setup(created.workspace.id, chatbot.id, owner)


def events_of(response: Response) -> list[tuple[str, dict[str, Any]]]:
    parsed = []
    for block in response.text.strip().split("\n\n"):
        name_line, data_line = block.split("\n")
        assert name_line.startswith("event: ") and data_line.startswith("data: ")
        parsed.append((name_line[7:], json.loads(data_line[6:])))
    return parsed


async def analyze(client: AsyncClient, setup: Setup, url: str = URL) -> Response:
    return await client.post(setup.url("/analyze"), json={"url": url})


async def draft(session: AsyncSession, setup: Setup, harness: Harness, client: AsyncClient) -> UUID:
    harness.user = setup.owner
    response = await analyze(client, setup)
    assert response.status_code == 200, response.text
    return UUID(events_of(response)[-1][1]["source_id"])


# ------------------------------------------------------------------------ authorization

SOURCE, CHUNK = uuid4(), uuid4()
ROUTES: list[tuple[str, str, dict[str, Any] | None, bool]] = [
    # method, path after /knowledge, body, writes
    ("GET", "/sources", None, False),
    ("GET", f"/sources/{SOURCE}", None, False),
    ("POST", "/analyze", {"url": URL}, True),
    ("PATCH", f"/sources/{SOURCE}/chunks/{CHUNK}", {"text": "New text."}, True),
    ("DELETE", f"/sources/{SOURCE}/chunks/{CHUNK}", None, True),
    ("POST", f"/sources/{SOURCE}/approve", None, True),
    ("POST", f"/sources/{SOURCE}/discard-draft", None, True),
    ("DELETE", f"/sources/{SOURCE}", None, True),
]


@pytest.mark.parametrize(
    "status", [MemberStatus.INVITED, MemberStatus.SUSPENDED, MemberStatus.REMOVED]
)
@pytest.mark.parametrize(("method", "path", "body", "writes"), ROUTES)
async def test_people_who_are_not_active_members_get_404_on_every_route(
    client: AsyncClient,
    harness: Harness,
    db_session: AsyncSession,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    writes: bool,
    status: MemberStatus,
) -> None:
    setup = await make_setup(db_session, f"kn-api-{status.value.lower()}-{uuid4().hex[:6]}")
    harness.user = await member(db_session, setup.workspace_id, WorkspaceRole.ADMIN, status)

    response = await client.request(method, setup.url(path), json=body)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "workspace_not_found"


@pytest.mark.parametrize(("method", "path", "body", "writes"), ROUTES)
async def test_a_stranger_gets_404_and_an_anonymous_caller_401(
    client: AsyncClient,
    harness: Harness,
    db_session: AsyncSession,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    writes: bool,
) -> None:
    setup = await make_setup(db_session, f"kn-api-stranger-{uuid4().hex[:6]}")
    other = await make_setup(db_session, f"kn-api-other-{uuid4().hex[:6]}")
    harness.user = other.owner
    stranger = await client.request(method, setup.url(path), json=body)
    harness.user = None
    anonymous = await client.request(method, setup.url(path), json=body)

    assert stranger.status_code == 404
    assert anonymous.status_code == 401


@pytest.mark.parametrize(
    "role", [WorkspaceRole.ADVISOR, WorkspaceRole.TESTER, WorkspaceRole.VIEWER]
)
@pytest.mark.parametrize(("method", "path", "body", "writes"), ROUTES)
async def test_members_who_are_not_owner_or_admin_may_read_but_not_write(
    client: AsyncClient,
    harness: Harness,
    db_session: AsyncSession,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    writes: bool,
    role: WorkspaceRole,
) -> None:
    setup = await make_setup(db_session, f"kn-api-{role.value.lower()}-{uuid4().hex[:6]}")
    harness.user = await member(db_session, setup.workspace_id, role)

    response = await client.request(method, setup.url(path), json=body)

    if writes:
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"
        assert harness.fetch.calls == []
    else:
        assert response.status_code in (200, 404)
        assert response.json() == [] or response.json()["error"]["code"] == "source_not_found"


@pytest.mark.parametrize("role", [WorkspaceRole.OWNER, WorkspaceRole.ADMIN])
async def test_owner_and_admin_can_write(
    client: AsyncClient,
    harness: Harness,
    db_session: AsyncSession,
    role: WorkspaceRole,
) -> None:
    setup = await make_setup(db_session, f"kn-api-write-{role.value.lower()}")
    harness.user = await member(db_session, setup.workspace_id, role)

    response = await analyze(client, setup)

    assert response.status_code == 200
    assert events_of(response)[-1][0] == "done"


async def test_authorization_runs_before_the_body_is_read(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-before-body")
    harness.user = await member(db_session, setup.workspace_id, WorkspaceRole.VIEWER)
    outsider = await make_setup(db_session, "kn-api-before-body-2")

    forbidden = await client.post(setup.url("/analyze"), content=b"not json at all {")
    harness.user = outsider.owner
    unknown = await client.post(setup.url("/analyze"), content=b"x" * 10_000)

    assert forbidden.status_code == 403
    assert unknown.status_code == 404


# ------------------------------------------------------------------------ the stream


async def test_analyze_streams_the_events_in_order_and_leaves_a_draft(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-stream")
    harness.user = setup.owner
    harness.fetch = Fetch(PAGE)
    harness.model = Model(
        chunks_json(("Hours", "Open Monday to Friday.")),
        chunks_json(("Prices", "A repair costs 20 euros.")),
    )

    response = await analyze(client, setup)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    names = [name for name, _ in events_of(response)]
    assert names == [
        *("started", "fetching", "fetched", "reading", "section", "chunk"),
        *("section", "chunk", "done"),
    ]
    listed = (await client.get(setup.url("/sources"))).json()
    assert [(s["url"], s["status"], s["draft_chunks"], s["active_chunks"]) for s in listed] == [
        (URL, "DRAFT", 2, 0)
    ]
    detail = (await client.get(setup.url(f"/sources/{listed[0]['id']}"))).json()
    assert [c["heading"] for c in detail["draft"]] == ["Hours", "Prices"]
    assert detail["active"] == []


async def test_a_failed_analysis_ends_with_an_error_event_and_no_draft(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-failed")
    harness.user = setup.owner
    harness.model = Model(fallback="this is not json")

    response = await analyze(client, setup)

    assert response.status_code == 200
    name, data = events_of(response)[-1]
    assert (name, data["code"]) == ("error", "model_failed")
    listed = (await client.get(setup.url("/sources"))).json()
    assert [(s["status"], s["draft_chunks"], s["error_code"]) for s in listed] == [
        ("FAILED", 0, "model_failed")
    ]


async def test_what_stops_an_analysis_before_it_starts_is_a_normal_http_error(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-prestream")
    harness.user = setup.owner

    elsewhere = await analyze(client, setup, "https://other.example.org/page")
    assert (elsewhere.status_code, elsewhere.json()["error"]["code"]) == (422, "url_not_allowed")
    assert elsewhere.headers["content-type"].startswith("application/json")

    harness.settings = get_settings().model_copy(update={"knowledge_analyses_per_hour": 1})
    first = await analyze(client, setup)
    assert first.status_code == 200
    limited = await analyze(client, setup, f"{ORIGIN}/other")
    assert (limited.status_code, limited.json()["error"]["code"]) == (429, "limit_reached")

    source = await db_session.scalar(select(KnowledgeSource).where(KnowledgeSource.url == URL))
    assert source is not None
    source.status, source.analysis_started_at = SourceStatus.ANALYZING, func.now()
    await db_session.flush()
    harness.settings = get_settings()
    busy = await analyze(client, setup)
    assert (busy.status_code, busy.json()["error"]["code"]) == (409, "analysis_in_progress")
    assert busy.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize(
    ("spec_version", "fails_on"),
    [("2.3", "event: fetching"), ("2.4", "event: fetching"), ("2.4", "response.start")],
)
async def test_a_client_that_disconnects_cancels_the_analysis_and_removes_the_draft(
    app: Any, harness: Harness, db_session: AsyncSession, spec_version: str, fails_on: str
) -> None:
    """ASGI 2.3 (uvicorn) sends a disconnect message; 2.4 makes ``send`` fail instead."""
    setup = await make_setup(
        db_session, f"kn-api-disconnect-{spec_version.replace('.', '')}-{fails_on[-5:]}"
    )
    harness.user = setup.owner
    never = asyncio.Event()

    async def hang(*args: Any, **kwargs: Any) -> Any:
        await never.wait()

    harness.fetch = hang  # type: ignore[assignment]
    seen = asyncio.Event()
    body = json.dumps({"url": URL}).encode()
    sent_body = False

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await (seen.wait() if fails_on != "response.start" else asyncio.sleep(3600))
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if fails_on == "response.start":  # gone before the first byte of the response
            if message["type"] == "http.response.start":
                raise OSError("the client is gone")
        elif message["type"] == "http.response.body" and fails_on.encode() in message["body"]:
            seen.set()
            if spec_version == "2.4":
                raise OSError("the client is gone")

    path = setup.url("/analyze")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "http_version": "1.1",
        "method": "POST",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
        "scheme": "http",
        "root_path": "",
    }
    async with asyncio.timeout(10):
        with contextlib.suppress(Exception):  # 2.4: the dropped connection surfaces here
            await app(scope, receive, send)
        if spec_version == "2.4":
            # the response closes the analysis itself, so nothing is left running
            assert harness.sessions_closed.is_set()
        # on 2.3 the draft is removed by a task that can outlive the cancelled request
        await harness.sessions_closed.wait()

    source = await db_session.scalar(select(KnowledgeSource).where(KnowledgeSource.url == URL))
    assert source is not None
    assert (source.status, source.draft_revision, source.error_code) == (
        SourceStatus.FAILED,
        None,
        "cancelled",
    )
    assert await db_session.scalar(select(func.count()).select_from(KnowledgeChunk)) == 0


async def test_every_change_is_committed_and_reading_changes_nothing(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    """The tests share one session, so a missing commit would hide: count them."""
    setup = await make_setup(db_session, "kn-api-commits")
    harness.user = setup.owner
    harness.model = Model(fallback=chunks_json(("A", "Fact one."), ("B", "Fact two.")))
    source_id = await draft(db_session, setup, harness, client)
    # the analysis is accepted and committed before it starts streaming
    assert harness.commits_when_analysis_began is not None
    assert harness.commits_when_analysis_began >= 1
    first, second = (await client.get(setup.url(f"/sources/{source_id}"))).json()["draft"]
    changes = [
        ("PATCH", f"/sources/{source_id}/chunks/{second['id']}", {"text": "Changed."}),
        ("DELETE", f"/sources/{source_id}/chunks/{first['id']}", None),
        ("POST", f"/sources/{source_id}/approve", None),
        ("POST", f"/sources/{source_id}/discard-draft", None),
        ("DELETE", f"/sources/{source_id}", None),
    ]
    for method, path, payload in changes:
        before = harness.commits
        response = await client.request(method, setup.url(path), json=payload)
        assert response.status_code < 300, response.text
        assert harness.commits == before + 1, f"{method} {path} did not commit"
    before = harness.commits
    await client.get(setup.url("/sources"))
    assert harness.commits == before


# ------------------------------------------------------------------------ review


async def test_a_draft_can_be_edited_trimmed_approved_and_then_found(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-review")
    harness.model = Model(
        chunks_json(("Hours", "Open Monday to Friday."), ("Noise", "Subscribe to our newsletter."))
    )
    source_id = await draft(db_session, setup, harness, client)
    detail = (await client.get(setup.url(f"/sources/{source_id}"))).json()
    hours, noise = detail["draft"]

    edited = await client.patch(
        setup.url(f"/sources/{source_id}/chunks/{hours['id']}"),
        json={"text": "Open Monday to Saturday."},
    )
    assert edited.status_code == 200
    assert (edited.json()["text"], edited.json()["edited_by_human"]) == (
        "Open Monday to Saturday.",
        True,
    )
    deleted = await client.delete(setup.url(f"/sources/{source_id}/chunks/{noise['id']}"))
    assert deleted.status_code == 204
    assert (
        await knowledge_search.search(db_session, setup.workspace_id, setup.chatbot_id, "Saturday")
        == []
    )

    approved = await client.post(setup.url(f"/sources/{source_id}/approve"))

    assert approved.status_code == 204
    source = await db_session.get(KnowledgeSource, source_id)
    assert source is not None and source.approved_by == setup.owner.user_id
    hits = await knowledge_search.search(
        db_session, setup.workspace_id, setup.chatbot_id, "Saturday"
    )
    assert [hit.text for hit in hits] == ["Open Monday to Saturday."]
    again = await client.post(setup.url(f"/sources/{source_id}/approve"))
    assert (again.status_code, again.json()["error"]["code"]) == (409, "nothing_to_approve")


async def test_an_invalid_edit_is_a_422_that_does_not_echo_the_text(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-bad-edit")
    source_id = await draft(db_session, setup, harness, client)
    chunk = (await client.get(setup.url(f"/sources/{source_id}"))).json()["draft"][0]
    path = setup.url(f"/sources/{source_id}/chunks/{chunk['id']}")

    empty = await client.patch(path, json={})
    control = await client.patch(path, json={"text": "SECRET-TEXT \x07 bell"})
    too_long = await client.patch(path, json={"heading": "SECRET-HEADING" + "x" * 500})

    assert [r.status_code for r in (empty, control, too_long)] == [422, 422, 422]
    assert "SECRET" not in control.text + too_long.text


async def test_discarding_a_draft_and_deleting_a_source(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-discard")
    source_id = await draft(db_session, setup, harness, client)

    discarded = await client.post(setup.url(f"/sources/{source_id}/discard-draft"))
    assert discarded.status_code == 204
    assert (await client.get(setup.url("/sources"))).json() == []

    other_id = await add_source(
        db_session, setup.workspace_id, setup.chatbot_id, f"{ORIGIN}/x", ("A", "Fact.")
    )
    removed = await client.delete(setup.url(f"/sources/{other_id}"))
    assert removed.status_code == 204
    assert (await client.get(setup.url(f"/sources/{other_id}"))).status_code == 404


# ------------------------------------------------------------------------ isolation


async def test_ids_of_another_workspace_or_chatbot_give_404(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    mine = await make_setup(db_session, "kn-api-iso-a")
    theirs = await make_setup(db_session, "kn-api-iso-b")
    sibling = await chatbots.create_chatbot(
        db_session,
        mine.workspace_id,
        CreateChatbot(name="Other", config=ChatbotConfig(instructions="Help.")),
    )
    foreign_source = await add_source(
        db_session, theirs.workspace_id, theirs.chatbot_id, URL, ("A", "Secret fact.")
    )
    sibling_source = await add_source(
        db_session, mine.workspace_id, sibling.id, URL, ("B", "Sibling fact.")
    )
    harness.user = mine.owner
    attempts = [
        ("GET", mine.url(f"/sources/{foreign_source}")),
        ("GET", mine.url(f"/sources/{sibling_source}")),
        ("POST", mine.url(f"/sources/{foreign_source}/approve")),
        ("DELETE", mine.url(f"/sources/{sibling_source}")),
    ]

    for method, path in attempts:
        response = await client.request(method, path)
        assert (response.status_code, response.json()["error"]["code"]) == (404, "source_not_found")
    # a chatbot that is not in my workspace, on any route
    for method, suffix, body in [("GET", "/sources", None), ("POST", "/analyze", {"url": URL})]:
        path = mine.url(suffix, chatbot_id=theirs.chatbot_id)
        response = await client.request(method, path, json=body)
        assert (response.status_code, response.json()["error"]["code"]) == (
            404,
            "chatbot_not_found",
        )
    assert harness.fetch.calls == []
    still = await db_session.scalar(select(func.count()).select_from(KnowledgeSource))
    assert still == 2


# ------------------------------------------------------------------------ hostile input


async def test_malformed_or_oversized_bodies_are_rejected_without_echoing_them(
    client: AsyncClient, harness: Harness, db_session: AsyncSession
) -> None:
    setup = await make_setup(db_session, "kn-api-bodies")
    harness.user = setup.owner
    path = setup.url("/analyze")

    not_json = await client.post(path, content=b"SECRET-BODY {")
    wrong_type = await client.post(path, json={"url": ["SECRET-URL"]})
    extra = await client.post(path, json={"url": URL, "unexpected": "SECRET-VALUE"})
    huge = await client.post(path, content=b'{"url": "' + b"x" * 50_000 + b'"}')

    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"url": "'
        for _ in range(10):
            yield b"x" * 1_000
        yield b'"}'

    streamed = await client.post(path, content=chunks())  # no content-length to check early

    statuses = [r.status_code for r in (not_json, wrong_type, extra, huge, streamed)]
    assert statuses == [422, 422, 422, 413, 413]
    assert "SECRET" not in not_json.text + wrong_type.text + extra.text + huge.text
    assert harness.fetch.calls == []


async def test_page_text_and_urls_are_not_logged(
    client: AsyncClient,
    harness: Harness,
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = await make_setup(db_session, "kn-api-logs")
    harness.user = setup.owner
    harness.fetch = Fetch(ONE_SECTION.replace("We repair", "ZEBRA-PAGE-TEXT we repair"))
    harness.model = Model(fallback=chunks_json(("Hours", "ZEBRA-CHUNK-TEXT opens daily.")))

    with caplog.at_level(logging.DEBUG):
        response = await analyze(client, setup)
        assert response.status_code == 200
        source_id = events_of(response)[-1][1]["source_id"]
        await client.post(setup.url(f"/sources/{source_id}/approve"))

    assert "ZEBRA" not in caplog.text
