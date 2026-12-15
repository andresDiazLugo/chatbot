import os
from collections.abc import AsyncIterator

import pytest

# Settings are validated at startup; tests provide a local database URL.
# Integration tests expect the Docker Compose database with migrations applied
# (see backend/README.md).
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://microhub:microhub@localhost:5433/microhub"
)
os.environ.setdefault("ENVIRONMENT", "test")

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.config import get_settings


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """A session whose changes are rolled back after the test, even if the code commits."""
    engine = create_async_engine(str(get_settings().database_url))
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()
