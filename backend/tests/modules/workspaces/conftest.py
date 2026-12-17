"""Fixtures shared by the workspaces API tests."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from app.modules.identity import contract as identity
from app.modules.identity.contract import (
    AuthenticatedUser,
    CreateUser,
    NotAuthenticatedError,
    current_user,
)
from app.modules.identity.models import User
from app.modules.workspaces.contract import MemberStatus, WorkspaceRole
from app.modules.workspaces.models import WorkspaceMember
from app.shared.database import get_session
from app.shared.mail import get_mailer
from tests.factories import create_workspace
from tests.fakes.mailer import FakeMailer


class Actor:
    """The logged-in user for the next requests, and the commits the app has made."""

    def __init__(self) -> None:
        self.user: AuthenticatedUser | None = None
        self.commits = 0


@pytest.fixture
def actor() -> Actor:
    return Actor()


@pytest.fixture
def mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
async def client(
    app: FastAPI, db_session: AsyncSession, actor: Actor, mailer: FakeMailer
) -> AsyncIterator[AsyncClient]:
    real_commit = db_session.commit

    async def counting() -> None:
        actor.commits += 1
        await real_commit()

    db_session.commit = counting  # type: ignore[method-assign]

    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _user() -> AuthenticatedUser:
        if actor.user is None:
            raise NotAuthenticatedError("Authentication required")
        return actor.user

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[current_user] = _user
    app.dependency_overrides[get_mailer] = lambda: mailer
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client


async def new_user(
    session: AsyncSession,
    name: str = "Someone",
    email: str | None = None,
    *,
    verified: bool = False,
) -> AuthenticatedUser:
    user = await identity.create_user(
        session,
        CreateUser(
            display_name=name,
            email=email or f"{uuid4().hex[:8]}@example.com",
            locale="es-AR",
            timezone="UTC",
        ),
    )
    if verified:
        row = await session.get(User, user.id)
        assert row is not None
        row.email_verified_at = datetime.now(UTC)
        await session.flush()
    return AuthenticatedUser(user_id=user.id, session_id=uuid4())


async def member(
    session: AsyncSession,
    workspace_id: UUID,
    role: WorkspaceRole,
    status: MemberStatus = MemberStatus.ACTIVE,
) -> AuthenticatedUser:
    user = await new_user(session, role.value.title())
    session.add(
        WorkspaceMember(workspace_id=workspace_id, user_id=user.user_id, role=role, status=status)
    )
    await session.flush()
    return user


class Setup:
    def __init__(self, workspace_id: UUID, owner: AuthenticatedUser) -> None:
        self.workspace_id = workspace_id
        self.owner = owner
        self.url = f"/workspaces/{workspace_id}"


async def make_setup(session: AsyncSession, slug: str) -> Setup:
    created = await create_workspace(session, slug)
    owner = AuthenticatedUser(user_id=created.owner_user_id, session_id=uuid4())
    return Setup(created.workspace.id, owner)
