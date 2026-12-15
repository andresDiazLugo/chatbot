"""Transaction-scoped PostgreSQL advisory locks.

Use them to serialize check-then-write steps that a unique constraint cannot protect,
such as counting records against a plan limit before inserting one more. The lock is
released automatically when the transaction ends.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def lock_workspace_scope(session: AsyncSession, workspace_id: UUID, scope: str) -> None:
    """Wait until no other transaction holds ``scope`` for this workspace, then hold it."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"{scope}:{workspace_id}"},
    )
