"""The analyze-page and approve-knowledge commands."""

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import AddWebChannel, CreateChatbot
from app.chatbot.knowledge import cli
from app.chatbot.knowledge import search as knowledge_search
from app.chatbot.knowledge.analysis import AnalysisDeps
from app.chatbot.knowledge.fetcher import FetchedPage
from app.chatbot.policy import ForbiddenError, WorkspaceNotFoundError
from app.cli import build_parser
from app.config import get_settings
from app.modules.identity import contract as identity
from app.modules.identity.contract import CreateUser
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole
from app.modules.workspaces.models import WorkspaceMember
from app.shared.errors import AppError
from tests.factories import create_workspace
from tests.fakes.knowledge import FILLER, Fetch, Model, chunks_json

pytestmark = pytest.mark.integration

ORIGIN = "https://shop.example.com"
URL = f"{ORIGIN}/prices"
PAGE = f"<html><head><title>Shop</title></head><body><p>{FILLER}</p></body></html>"


@pytest.fixture(autouse=True)
def _same_session(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    @asynccontextmanager
    async def _factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    monkeypatch.setattr(cli, "get_session_factory", lambda: _factory)


def deps(model: Model | None) -> AnalysisDeps:
    return AnalysisDeps(
        fetch=Fetch(PAGE),
        model=model,
        model_name="gpt-6-luna",
        settings=get_settings(),
    )


class Setup:
    def __init__(self, workspace_id: UUID, chatbot_id: UUID, owner_id: UUID) -> None:
        self.workspace_id, self.chatbot_id, self.owner_id = workspace_id, chatbot_id, owner_id

    def args(self, **extra: object) -> argparse.Namespace:
        return argparse.Namespace(
            workspace_id=self.workspace_id,
            chatbot_id=self.chatbot_id,
            user_id=self.owner_id,
            **extra,
        )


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
    return Setup(created.workspace.id, chatbot.id, created.owner_user_id)


async def test_analyze_page_prints_the_events_and_approve_knowledge_activates_the_draft(
    db_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    setup = await make_setup(db_session, "kn-cli-flow")
    model = Model(fallback=chunks_json(("Hours", "Open Monday to Friday.")))

    summary = await cli.analyze_page(setup.args(url=URL), deps(model))

    printed = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in printed] == [
        *("started", "fetching", "fetched", "reading", "section", "chunk", "done")
    ]
    source_id = summary.split("source ")[1].split(")")[0]
    assert (
        await knowledge_search.search(db_session, setup.workspace_id, setup.chatbot_id, "Monday")
        == []
    )  # still a draft

    approved = await cli.approve_knowledge(setup.args(source_id=UUID(source_id)))

    assert source_id in approved
    hits = await knowledge_search.search(db_session, setup.workspace_id, setup.chatbot_id, "Monday")
    assert [hit.text for hit in hits] == ["Open Monday to Friday."]


async def test_analyze_page_fails_with_the_error_code_when_the_analysis_fails(
    db_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    setup = await make_setup(db_session, "kn-cli-fail")

    with pytest.raises(AppError) as failure:
        await cli.analyze_page(setup.args(url=URL), deps(Model(fallback="not json")))

    assert failure.value.code == "model_failed"
    assert capsys.readouterr().out.splitlines()[-1].startswith("error")


async def test_analyze_page_without_a_model_says_so(db_session: AsyncSession) -> None:
    setup = await make_setup(db_session, "kn-cli-nomodel")

    with pytest.raises(AppError) as failure:
        await cli.analyze_page(setup.args(url=URL), deps(None))

    assert failure.value.code == "model_unavailable"


async def test_both_commands_commit_their_work(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await make_setup(db_session, "kn-cli-commits")
    commits = 0
    real_commit = db_session.commit

    async def counting() -> None:
        nonlocal commits
        commits += 1
        await real_commit()

    monkeypatch.setattr(db_session, "commit", counting)
    model = Model(fallback=chunks_json(("Hours", "Open Monday to Friday.")))
    live = deps(model)
    commits_when_fetching: list[int] = []
    real_fetch = live.fetch

    async def spying(url: str, allowed: tuple[str, ...], **options: Any) -> FetchedPage:
        commits_when_fetching.append(commits)
        return await real_fetch(url, allowed, **options)

    summary = await cli.analyze_page(
        setup.args(url=URL),
        AnalysisDeps(fetch=spying, model=model, model_name="gpt-6-luna", settings=live.settings),
    )
    assert commits_when_fetching[0] >= 1  # the analysis was accepted and committed first
    commits_before_approving = commits
    source_id = UUID(summary.split("source ")[1].split(")")[0])

    await cli.approve_knowledge(setup.args(source_id=source_id))

    assert commits == commits_before_approving + 1


async def test_the_commands_are_registered() -> None:
    parser = build_parser()
    ids = [str(uuid4()) for _ in range(3)]

    analyze = parser.parse_args(
        [
            "analyze-page",
            "--workspace-id",
            ids[0],
            "--chatbot-id",
            ids[1],
            "--user-id",
            ids[2],
            "--url",
            URL,
        ]
    )
    approve = parser.parse_args(
        [
            "approve-knowledge",
            "--workspace-id",
            ids[0],
            "--chatbot-id",
            ids[1],
            "--user-id",
            ids[2],
            "--source-id",
            ids[0],
        ]
    )

    assert (analyze.handler, approve.handler) == (cli.analyze_page, cli.approve_knowledge)


async def test_the_commands_check_the_person_like_the_api_does(
    db_session: AsyncSession,
) -> None:
    setup = await make_setup(db_session, "kn-cli-auth")
    viewer = await identity.create_user(
        db_session, CreateUser(display_name="Viewer", locale="es-AR", timezone="UTC")
    )
    db_session.add(
        WorkspaceMember(
            workspace_id=setup.workspace_id,
            user_id=viewer.id,
            role=WorkspaceRole.VIEWER,
            status=MemberStatus.ACTIVE,
        )
    )
    await db_session.flush()
    outsider = uuid4()

    with pytest.raises(ForbiddenError):
        await cli.analyze_page(
            argparse.Namespace(
                workspace_id=setup.workspace_id,
                chatbot_id=setup.chatbot_id,
                user_id=viewer.id,
                url=URL,
            ),
            deps(Model(fallback=chunks_json(("A", "Fact.")))),
        )
    with pytest.raises(WorkspaceNotFoundError):
        await cli.approve_knowledge(
            argparse.Namespace(
                workspace_id=setup.workspace_id,
                chatbot_id=setup.chatbot_id,
                user_id=outsider,
                source_id=uuid4(),
            )
        )
