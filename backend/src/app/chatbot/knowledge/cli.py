"""Commands to analyze a page and approve what it taught the chatbot.

They check the person like the admin API does: ``--user-id`` must be an owner or admin of the
workspace. The model is the application's, so ``OPENAI_API_KEY`` must be set.
"""

import argparse
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from app.chatbot import policy
from app.chatbot.knowledge import analysis, review
from app.chatbot.knowledge.analysis import AnalysisDeps
from app.chatbot.knowledge.fetcher import fetch_page
from app.config import get_settings
from app.modules.identity.contract import AuthenticatedUser
from app.shared.database import get_session_factory
from app.shared.errors import AppError


class AnalysisFailedError(AppError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def register(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    analyze = subparsers.add_parser(
        "analyze-page", help="Read a page and save what it says as a draft, to review"
    )
    analyze.add_argument("--workspace-id", required=True, type=UUID)
    analyze.add_argument("--chatbot-id", required=True, type=UUID)
    analyze.add_argument("--user-id", required=True, type=UUID, help="An owner or admin")
    analyze.add_argument(
        "--url", required=True, help="A page on a site the chatbot's web chat allows"
    )
    analyze.set_defaults(handler=analyze_page)

    approve = subparsers.add_parser(
        "approve-knowledge", help="Make a page's draft the knowledge the chatbot uses"
    )
    approve.add_argument("--workspace-id", required=True, type=UUID)
    approve.add_argument("--chatbot-id", required=True, type=UUID)
    approve.add_argument("--user-id", required=True, type=UUID, help="An owner or admin")
    approve.add_argument("--source-id", required=True, type=UUID)
    approve.set_defaults(handler=approve_knowledge)


@asynccontextmanager
async def _live_deps() -> AsyncIterator[AnalysisDeps]:
    from app.chatbot.supervisor import open_supervisor

    settings = get_settings()
    async with open_supervisor(settings) as supervisor:
        yield AnalysisDeps(
            fetch=fetch_page,
            model=supervisor.chat_model if supervisor else None,
            model_name=settings.llm_model,
            settings=settings,
        )


def _person(args: argparse.Namespace) -> AuthenticatedUser:
    return AuthenticatedUser(user_id=args.user_id, session_id=uuid4())


async def analyze_page(args: argparse.Namespace, deps: AnalysisDeps | None = None) -> str:
    factory = get_session_factory()
    summary = ""
    # the model is opened first: an accepted analysis must start right away, or its draft
    # would keep the page locked until it goes stale
    async with _use(deps) as live:
        async with factory() as session:
            await policy.require_member(session, _person(args), args.workspace_id, write=True)
            ticket = await analysis.start_analysis(
                session,
                args.workspace_id,
                args.chatbot_id,
                args.user_id,
                args.url,
                live.settings,
            )
            await session.commit()
        async for event in analysis.analyze_page(factory, ticket, live):
            print(f"{event.name} {json.dumps(event.data)}")
            if event.name == "error":
                raise AnalysisFailedError(str(event.data["code"]), str(event.data["message"]))
            if event.name == "done":
                summary = (
                    f"Draft saved: {event.data['chunks']} chunks "
                    f"(source {event.data['source_id']}). Review it, then run approve-knowledge."
                )
    return summary


@asynccontextmanager
async def _use(deps: AnalysisDeps | None) -> AsyncIterator[AnalysisDeps]:
    if deps is not None:
        yield deps
        return
    async with _live_deps() as live:
        yield live


async def approve_knowledge(args: argparse.Namespace) -> str:
    async with get_session_factory()() as session:
        await policy.require_member(session, _person(args), args.workspace_id, write=True)
        await review.approve_source(
            session, args.workspace_id, args.chatbot_id, args.source_id, args.user_id
        )
        await session.commit()
    return f"Approved source {args.source_id}: the chatbot now uses it."
