"""Workspaces and members API: the workspaces a user belongs to and who is in them.

Translation only: the role rules are in ``policy`` and the use cases in ``service``. Every
active member reads; owners and admins rename; who may change or remove a member is decided
by ``policy`` for the role of the caller and of the member.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.modules.identity.contract import CurrentUser
from app.modules.workspaces import contract, policy
from app.modules.workspaces.contract import (
    AcceptInvitation,
    ChangeRole,
    CreateWorkspaceRequest,
    ForbiddenError,
    InvitationAlreadyExistsError,
    InvitationInfo,
    InvitationNotFoundError,
    InviteMember,
    MemberAlreadyExistsError,
    MemberInfo,
    MemberNotFoundError,
    MembershipInfo,
    SlugAlreadyTakenError,
    TooManyInvitationsError,
    UpdateWorkspace,
    WorkspaceInfo,
    WorkspaceNotFoundError,
    WorkspaceSummary,
)
from app.shared.database import get_session
from app.shared.errors import AppError
from app.shared.mail import Mailer, MailError, get_mailer
from app.shared.request_body import BodyTooLargeError, json_body, read_json

MAX_BODY_BYTES = 16_384  # a few short fields

router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def _body[ModelT: BaseModel](request: Request, model: type[ModelT]) -> ModelT:
    return await read_json(request, model, MAX_BODY_BYTES)


@router.post(
    "/workspaces",
    status_code=201,
    tags=["workspaces"],
    openapi_extra=json_body(CreateWorkspaceRequest),
)
async def create_workspace(
    request: Request, session: SessionDep, user: CurrentUser
) -> WorkspaceInfo:
    data = await _body(request, CreateWorkspaceRequest)
    created = await contract.create_workspace_for(session, user.user_id, data)
    await session.commit()
    return created


@router.get("/workspaces", tags=["workspaces"])
async def list_workspaces(session: SessionDep, user: CurrentUser) -> list[WorkspaceSummary]:
    return await contract.list_my_workspaces(session, user.user_id)


@router.get("/workspaces/{workspace_id}", tags=["workspaces"])
async def get_workspace(
    workspace_id: UUID, session: SessionDep, user: CurrentUser
) -> WorkspaceInfo:
    await policy.require_member(session, user, workspace_id, write=False)
    info = await contract.get_workspace(session, workspace_id)
    if info is None:
        raise WorkspaceNotFoundError("Workspace not found")
    return info


@router.patch(
    "/workspaces/{workspace_id}", tags=["workspaces"], openapi_extra=json_body(UpdateWorkspace)
)
async def update_workspace(
    workspace_id: UUID, request: Request, session: SessionDep, user: CurrentUser
) -> WorkspaceInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    data = await _body(request, UpdateWorkspace)
    updated = await contract.update_workspace(session, workspace_id, data)
    await session.commit()
    return updated


@router.get("/workspaces/{workspace_id}/members", tags=["members"])
async def list_members(
    workspace_id: UUID, session: SessionDep, user: CurrentUser
) -> list[MemberInfo]:
    await policy.require_member(session, user, workspace_id, write=False)
    return await contract.list_members(session, workspace_id)


@router.patch(
    "/workspaces/{workspace_id}/members/{user_id}",
    tags=["members"],
    openapi_extra=json_body(ChangeRole),
)
async def change_role(
    workspace_id: UUID, user_id: UUID, request: Request, session: SessionDep, user: CurrentUser
) -> MemberInfo:
    actor = await policy.require_member(session, user, workspace_id, write=True)
    data = await _body(request, ChangeRole)
    changed = await contract.change_role(session, workspace_id, actor, user_id, data.role)
    await session.commit()
    return changed


@router.delete("/workspaces/{workspace_id}/members/{user_id}", status_code=204, tags=["members"])
async def remove_member(
    workspace_id: UUID, user_id: UUID, session: SessionDep, user: CurrentUser
) -> Response:
    actor = await policy.require_member(session, user, workspace_id, write=False)
    await contract.remove_member(session, workspace_id, actor, user_id)
    await session.commit()
    return Response(status_code=204)


@router.post(
    "/workspaces/{workspace_id}/invitations",
    status_code=201,
    tags=["invitations"],
    openapi_extra=json_body(InviteMember),
)
async def invite_member(
    workspace_id: UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    mailer: Annotated[Mailer, Depends(get_mailer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> InvitationInfo:
    actor = await policy.require_member(session, user, workspace_id, write=True)
    data = await _body(request, InviteMember)
    invitation = await contract.invite_member(session, mailer, settings, workspace_id, actor, data)
    await session.commit()
    return invitation


@router.get("/workspaces/{workspace_id}/invitations", tags=["invitations"])
async def list_invitations(
    workspace_id: UUID, session: SessionDep, user: CurrentUser
) -> list[InvitationInfo]:
    await policy.require_member(session, user, workspace_id, write=True)
    return await contract.list_invitations(session, workspace_id)


@router.delete(
    "/workspaces/{workspace_id}/invitations/{invitation_id}",
    status_code=204,
    tags=["invitations"],
)
async def revoke_invitation(
    workspace_id: UUID, invitation_id: UUID, session: SessionDep, user: CurrentUser
) -> Response:
    actor = await policy.require_member(session, user, workspace_id, write=True)
    await contract.revoke_invitation(session, workspace_id, actor, invitation_id)
    await session.commit()
    return Response(status_code=204)


@router.post("/invitations/accept", tags=["invitations"], openapi_extra=json_body(AcceptInvitation))
async def accept_invitation(
    request: Request, session: SessionDep, user: CurrentUser
) -> MembershipInfo:
    data = await _body(request, AcceptInvitation)
    membership = await contract.accept_invitation(session, user.user_id, data.token)
    await session.commit()
    return membership


# ------------------------------------------------------------------------ error bodies

STATUS_BY_CODE: dict[str, int] = {
    WorkspaceNotFoundError.code: 404,
    MemberNotFoundError.code: 404,
    ForbiddenError.code: 403,
    SlugAlreadyTakenError.code: 409,
    InvitationNotFoundError.code: 404,
    InvitationAlreadyExistsError.code: 409,
    MemberAlreadyExistsError.code: 409,
    TooManyInvitationsError.code: 422,
    MailError.code: 502,
    BodyTooLargeError.code: 413,
}


async def _app_error_handler(request: Request, exc: Exception) -> Response:
    del request
    if not isinstance(exc, AppError):
        raise exc
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}},
        status_code=STATUS_BY_CODE[exc.code],
    )


def install_error_handlers(app: FastAPI) -> None:
    for error_class in (
        MemberNotFoundError,
        ForbiddenError,
        SlugAlreadyTakenError,
        InvitationNotFoundError,
        InvitationAlreadyExistsError,
        MemberAlreadyExistsError,
        TooManyInvitationsError,
        MailError,
        BodyTooLargeError,
    ):
        app.add_exception_handler(error_class, _app_error_handler)


__all__ = ["install_error_handlers", "router"]
