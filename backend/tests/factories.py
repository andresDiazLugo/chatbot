"""Helpers that create records through public contracts, for integration tests."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.workspaces import contract as workspaces


async def create_workspace(session: AsyncSession, slug: str) -> workspaces.CreatedWorkspace:
    return await workspaces.create_workspace_with_owner(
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
