"""Micro-apps of a workspace: list them with their state and switch them on or off.

Lives in the chatbot because only the chatbot reads the manifests. Every active member reads;
owners and admins switch. The key must be a registered micro-app.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import policy
from app.chatbot.policy import ForbiddenError, WorkspaceNotFoundError
from app.chatbot.registry import ManifestRegistry, get_registry
from app.modules.identity.contract import CurrentUser
from app.modules.workspaces import contract as workspaces
from app.shared.contracts import Contract
from app.shared.database import get_session
from app.shared.errors import AppError
from app.shared.request_body import BodyTooLargeError, json_body, read_json

MAX_BODY_BYTES = 1_024

router = APIRouter(prefix="/workspaces/{workspace_id}/microapps", tags=["microapps"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
RegistryDep = Annotated[ManifestRegistry, Depends(get_registry)]


class MicroappNotFoundError(AppError):
    code = "microapp_not_found"


class MicroappInfo(Contract):
    key: str
    name: str
    description: str
    enabled: bool


class SetMicroapp(Contract):
    enabled: bool


@router.get("")
async def list_microapps(
    workspace_id: UUID, session: SessionDep, user: CurrentUser, registry: RegistryDep
) -> list[MicroappInfo]:
    await policy.require_member(session, user, workspace_id, write=False)
    enabled = await workspaces.list_enabled_microapps(session, workspace_id)
    return [
        MicroappInfo(key=m.key, name=m.name, description=m.description, enabled=m.key in enabled)
        for m in registry.manifests()
    ]


@router.put("/{key}", openapi_extra=json_body(SetMicroapp))
async def set_microapp(
    workspace_id: UUID,
    key: str,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    registry: RegistryDep,
) -> MicroappInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    data = await read_json(request, SetMicroapp, MAX_BODY_BYTES)
    manifest = registry.manifest(key)
    if manifest is None:
        raise MicroappNotFoundError(f"Micro-app not found: {key}")
    await workspaces.set_microapp_enabled(session, workspace_id, key, enabled=data.enabled)
    await session.commit()
    return MicroappInfo(
        key=manifest.key,
        name=manifest.name,
        description=manifest.description,
        enabled=data.enabled,
    )


STATUS_BY_CODE: dict[str, int] = {
    WorkspaceNotFoundError.code: 404,
    ForbiddenError.code: 403,
    MicroappNotFoundError.code: 404,
    BodyTooLargeError.code: 413,
}


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    del request
    if not isinstance(exc, AppError):
        raise exc
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}},
        status_code=STATUS_BY_CODE[exc.code],
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(MicroappNotFoundError, _app_error_handler)


__all__ = ["install_error_handlers", "router"]
