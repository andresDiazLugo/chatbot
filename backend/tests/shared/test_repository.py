from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.workspaces import contract as workspaces
from app.shared.database import WorkspaceOwnedModel
from app.shared.repository import BaseRepository

pytestmark = pytest.mark.integration


class SampleRecord(WorkspaceOwnedModel):
    __tablename__ = "test_sample_records"

    name: Mapped[str] = mapped_column()


class SampleRepository(BaseRepository[SampleRecord]):
    model = SampleRecord


@pytest.fixture
async def session(db_session: AsyncSession) -> AsyncIterator[AsyncSession]:
    table = WorkspaceOwnedModel.metadata.tables["test_sample_records"]
    connection = await db_session.connection()
    await connection.run_sync(table.create)  # rolled back with the test transaction
    yield db_session


async def make_workspace(session: AsyncSession, slug: str) -> UUID:
    created = await workspaces.create_workspace_with_owner(
        session,
        workspaces.CreateWorkspace(
            name=slug,
            slug=slug,
            timezone="UTC",
            locale="es-AR",
            currency="ARS",
            owner_display_name="Owner",
        ),
    )
    return created.workspace.id


async def test_get_returns_a_record_of_the_same_workspace(session: AsyncSession) -> None:
    repository = SampleRepository(session)
    workspace_id = await make_workspace(session, "repo-mine")
    record = await repository.add(SampleRecord(workspace_id=workspace_id, name="mine"))

    found = await repository.get(workspace_id, record.id)

    assert found is not None
    assert found.name == "mine"


async def test_get_never_returns_a_record_of_another_workspace(session: AsyncSession) -> None:
    repository = SampleRepository(session)
    owner_workspace = await make_workspace(session, "repo-owner")
    other_workspace = await make_workspace(session, "repo-other")
    record = await repository.add(SampleRecord(workspace_id=owner_workspace, name="theirs"))

    found = await repository.get(other_workspace, record.id)

    assert found is None
