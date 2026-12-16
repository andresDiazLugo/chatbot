"""Admin API of web channels: origins, look and behavior, page rules and the public key.

Owners and admins write; the other active members read. Page rules are returned with their
``context`` here, which the public configuration never has.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot.contract import (
    AddWebChannel,
    ChannelNotFoundError,
    ChatbotNotFoundError,
    PageRuleInfo,
    TooManyPageRulesError,
    UpdateWebChannel,
    WebChannelInfo,
)
from app.chatbot.widget import policy
from app.chatbot.widget.pages import MAX_RULES_PER_CHANNEL, PageRule
from app.chatbot.widget.policy import ForbiddenError, WorkspaceNotFoundError
from app.modules.identity.contract import CurrentUser
from app.modules.plans.contract import PlanLimitExceededError
from app.shared.contracts import Contract
from app.shared.database import get_session
from app.shared.errors import AppError

MAX_BODY_BYTES = 1_048_576  # 50 rules with 4000 characters of context each fit well inside

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["web-channels"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]


class PageRulesBody(Contract):
    rules: tuple[PageRule, ...]


async def _body[ModelT: BaseModel](request: Request, model: type[ModelT]) -> ModelT:
    """The JSON body as ``model``. Parsed from JSON text because the contracts are strict
    (a list becomes a tuple, a string an enum only that way). Never echoes the input."""
    size = request.headers.get("content-length")
    if size is not None and size.isdigit() and int(size) > MAX_BODY_BYTES:
        raise _TooLargeError("The request is too large")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_BODY_BYTES:
            raise _TooLargeError("The request is too large")
    try:
        return model.model_validate_json(bytes(raw))
    except ValidationError as error:
        errors = [
            {"type": e["type"], "loc": ("body", *e["loc"]), "msg": e["msg"]} for e in error.errors()
        ]
        raise RequestValidationError(errors) from error


class _TooLargeError(AppError):
    code = "body_too_large"


@router.post("/chatbots/{chatbot_id}/web-channels", status_code=201)
async def create_web_channel(
    workspace_id: UUID, chatbot_id: UUID, request: Request, session: SessionDep, user: CurrentUser
) -> WebChannelInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    data = await _body(request, AddWebChannel)
    return await chatbots.add_web_channel(session, workspace_id, chatbot_id, data)


@router.get("/web-channels/{channel_id}")
async def get_web_channel(
    workspace_id: UUID, channel_id: UUID, session: SessionDep, user: CurrentUser
) -> WebChannelInfo:
    await policy.require_member(session, user, workspace_id, write=False)
    return await chatbots.get_web_channel(session, workspace_id, channel_id)


@router.patch("/web-channels/{channel_id}")
async def update_web_channel(
    workspace_id: UUID, channel_id: UUID, request: Request, session: SessionDep, user: CurrentUser
) -> WebChannelInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    data = await _body(request, UpdateWebChannel)
    return await chatbots.update_web_channel(session, workspace_id, channel_id, data)


@router.post("/web-channels/{channel_id}/rotate-key")
async def rotate_key(
    workspace_id: UUID, channel_id: UUID, session: SessionDep, user: CurrentUser
) -> WebChannelInfo:
    await policy.require_member(session, user, workspace_id, write=True)
    return await chatbots.rotate_public_key(session, workspace_id, channel_id)


@router.get("/web-channels/{channel_id}/page-rules")
async def list_page_rules(
    workspace_id: UUID, channel_id: UUID, session: SessionDep, user: CurrentUser
) -> list[PageRuleInfo]:
    await policy.require_member(session, user, workspace_id, write=False)
    return await chatbots.list_page_rules(session, workspace_id, channel_id)


@router.put("/web-channels/{channel_id}/page-rules")
async def replace_page_rules(
    workspace_id: UUID, channel_id: UUID, request: Request, session: SessionDep, user: CurrentUser
) -> list[PageRuleInfo]:
    await policy.require_member(session, user, workspace_id, write=True)
    body = await _body(request, PageRulesBody)
    return await chatbots.replace_page_rules(session, workspace_id, channel_id, body.rules)


# ------------------------------------------------------------------------ error bodies

STATUS_BY_CODE: dict[str, int] = {
    WorkspaceNotFoundError.code: 404,
    ChannelNotFoundError.code: 404,
    ChatbotNotFoundError.code: 404,
    ForbiddenError.code: 403,
    PlanLimitExceededError.code: 403,
    TooManyPageRulesError.code: 422,
    _TooLargeError.code: 413,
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
        ChannelNotFoundError,
        ChatbotNotFoundError,
        ForbiddenError,
        PlanLimitExceededError,
        TooManyPageRulesError,
        _TooLargeError,
    ):
        app.add_exception_handler(error_class, _app_error_handler)


__all__ = ["MAX_RULES_PER_CHANNEL", "install_error_handlers", "router"]
