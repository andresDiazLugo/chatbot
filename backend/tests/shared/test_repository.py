from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column

from app.config import get_settings
from app.shared.database import WorkspaceOwnedModel
from app.shared.repository import BaseRepository

pytestmark = pytest.mark.integration


class SampleRecord(WorkspaceOwnedModel):
    __tablename__ = "test_sample_records"

    name: Mapped[str] = mapped_column()


class SampleRepository(BaseRepository[SampleRecord]):
    model = SampleRecord


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(str(get_settings().database_url))
    table = WorkspaceOwnedModel.metadata.tables["test_sample_records"]
    async with engine.begin() as connection:
        await connection.run_sync(table.create, checkfirst=True)
    async with async_sessionmaker(engine)() as db_session:
        yield db_session
        await db_session.rollback()
    async with engine.begin() as connection:
        await connection.run_sync(table.drop)
    await engine.dispose()


async def test_get_returns_a_record_of_the_same_workspace(session: AsyncSession) -> None:
    repository = SampleRepository(session)
    workspace_id = uuid4()
    record = await repository.add(SampleRecord(workspace_id=workspace_id, name="mine"))

    found = await repository.get(workspace_id, record.id)

    assert found is not None
    assert found.name == "mine"


async def test_get_never_returns_a_record_of_another_workspace(session: AsyncSession) -> None:
    repository = SampleRepository(session)
    record = await repository.add(SampleRecord(workspace_id=uuid4(), name="theirs"))

    found = await repository.get(uuid4(), record.id)

    assert found is None
