"""Admin API of chatbots: create, edit the draft, versions and publish.

Owners and admins write; the other active members read. Every call is scoped to the workspace
of the URL, so the id of another workspace's chatbot is a plain 404.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot import policy
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import (
    ChatbotInfo,
    ChatbotNotFoundError,
    ChatbotVersionNotFoundError,
    CreateChatbot,
    NoDraftToPublishError,
    UnknownToolsError,
    VersionInfo,
)
from app.chatbot.policy import ForbiddenError, WorkspaceNotFoundError
from app.chatbot.request_body import BodyTooLargeError, json_body, read_json
from app.modules.identity.contract import CurrentUser
from app.modules.plans.contract import PlanLimitExceededError
from app.shared.database import get_session
from app.shared.errors import AppError

MAX_BODY_BYTES = 65_536  # a configuration is at most about 25 KB of text

router = APIRouter(prefix="/workspaces/{workspace_id}/chatbots", tags=["chatbots"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def _body[ModelT: BaseModel](request: Request, model: type[ModelT]) -> ModelT:
    return await read_json(request, model, MAX_BODY_BYTES)


@router.get("")
async def list_chatbots(
    workspace_id: UUID, session: SessionDep, user: CurrentUser
) -> list[ChatbotInfo]:
    await policy.require_member(session, user, workspace_id, write=False)
    return await chatbots.list_chatbots(session, workspace_id)


@router.post("", status_code=201, openapi_extra=json_body(CreateChatbot))
async def create_chatbot(
    workspace_id: UUID, request: Request, session: SessionDep, user: CurrentUser
) -> ChatbotInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    data = await _body(request, CreateChatbot)
    created = await chatbots.create_chatbot(session, workspace_id, data, user.user_id)
    await session.commit()
    return created


@router.get("/{chatbot_id}")
async def get_chatbot(
    workspace_id: UUID, chatbot_id: UUID, session: SessionDep, user: CurrentUser
) -> ChatbotInfo:
    await policy.require_member(session, user, workspace_id, write=False)
    info = await chatbots.get_chatbot(session, workspace_id, chatbot_id)
    if info is None:
        raise ChatbotNotFoundError(f"Chatbot not found: {chatbot_id}")
    return info


@router.get("/{chatbot_id}/versions")
async def list_versions(
    workspace_id: UUID, chatbot_id: UUID, session: SessionDep, user: CurrentUser
) -> list[VersionInfo]:
    await policy.require_member(session, user, workspace_id, write=False)
    return await chatbots.list_versions(session, workspace_id, chatbot_id)


@router.put("/{chatbot_id}/draft", openapi_extra=json_body(ChatbotConfig))
async def save_draft(
    workspace_id: UUID, chatbot_id: UUID, request: Request, session: SessionDep, user: CurrentUser
) -> ChatbotInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    config = await _body(request, ChatbotConfig)
    saved = await chatbots.save_draft(session, workspace_id, chatbot_id, config, user.user_id)
    await session.commit()
    return saved


@router.post("/{chatbot_id}/versions/{version_number}/restore")
async def restore_version(
    workspace_id: UUID,
    chatbot_id: UUID,
    version_number: int,
    session: SessionDep,
    user: CurrentUser,
) -> ChatbotInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    restored = await chatbots.restore_version(
        session, workspace_id, chatbot_id, version_number, user.user_id
    )
    await session.commit()
    return restored


@router.post("/{chatbot_id}/publish")
async def publish_chatbot(
    workspace_id: UUID, chatbot_id: UUID, session: SessionDep, user: CurrentUser
) -> ChatbotInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    published = await chatbots.publish_draft(session, workspace_id, chatbot_id)
    await session.commit()
    return published


# ------------------------------------------------------------------------ error bodies

STATUS_BY_CODE: dict[str, int] = {
    WorkspaceNotFoundError.code: 404,
    ChatbotNotFoundError.code: 404,
    ChatbotVersionNotFoundError.code: 404,
    ForbiddenError.code: 403,
    PlanLimitExceededError.code: 403,
    NoDraftToPublishError.code: 409,
    UnknownToolsError.code: 422,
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
        WorkspaceNotFoundError,
        ChatbotNotFoundError,
        ChatbotVersionNotFoundError,
        ForbiddenError,
        PlanLimitExceededError,
        NoDraftToPublishError,
        UnknownToolsError,
        BodyTooLargeError,
    ):
        app.add_exception_handler(error_class, _app_error_handler)


__all__ = ["install_error_handlers", "router"]
