"""Generic repository with the operations every table needs.

A module's repository extends it and adds its own queries:

    class AppointmentRepository(BaseRepository[Appointment]):
        model = Appointment

        async def list_for_day(self, workspace_id: UUID, day: date) -> list[Appointment]:
            ...

Workspace scoping is mandatory for tenant-owned tables: queries on them must filter by
``workspace_id``. Methods here that take a ``workspace_id`` apply that filter.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.database import WorkspaceOwnedModel


class BaseRepository[ModelT: WorkspaceOwnedModel]:
    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, workspace_id: UUID, record_id: UUID) -> ModelT | None:
        """Return the record only if it belongs to the given workspace."""
        statement = select(self.model).where(
            self.model.id == record_id,
            self.model.workspace_id == workspace_id,
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def add(self, record: ModelT) -> ModelT:
        self.session.add(record)
        await self.session.flush()
        return record
