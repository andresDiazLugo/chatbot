"""``/auth`` endpoints. Translation only: every rule lives in ``auth.py``.

Emails are sent after the response: the use cases return the message to send, and a
background task delivers it, so the time to answer never depends on the mail server and
never reveals whether an address has an account.
"""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings, get_settings
from app.modules.identity import contract, http
from app.modules.identity.contract import (
    CurrentUser,
    NotAuthenticatedError,
    PendingEmail,
    Register,
    RequestMeta,
    SessionClient,
    SessionInfo,
    UserInfo,
)
from app.modules.identity.schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    ResetPasswordRequest,
    RevokedResponse,
    StatusResponse,
    VerifyEmailRequest,
)
from app.shared.database import get_session, get_session_factory
from app.shared.mail import Mailer, get_mailer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]
FactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]


def _meta(request: Request, settings: Settings) -> RequestMeta:
    return http.request_meta(request, settings)


async def _send_after_response(
    mailer: Mailer,
    factory: async_sessionmaker[AsyncSession],
    pending: PendingEmail,
    meta: RequestMeta,
) -> None:
    """Runs once the response is out, so nothing here can change it; failures are logged."""
    try:
        async with factory() as session:
            await contract.deliver_email(session, mailer, pending, meta)
    except Exception:
        # No traceback and no message: an error could echo the email, which holds a token.
        logger.warning("Email delivery task failed", extra={"kind": pending.kind})


@router.post("/register", status_code=status.HTTP_202_ACCEPTED)
async def register(
    body: RegisterRequest,
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    mailer: MailerDep,
    factory: FactoryDep,
    settings: SettingsDep,
) -> StatusResponse:
    meta = _meta(request, settings)
    data = Register(**body.model_dump())
    pending = await contract.register(session, data, meta, settings)
    if pending is not None:
        background.add_task(_send_after_response, mailer, factory, pending, meta)
    return StatusResponse()


@router.post("/verify-email", status_code=status.HTTP_204_NO_CONTENT)
async def verify_email(body: VerifyEmailRequest, session: SessionDep) -> None:
    await contract.verify_email(session, body.token)


@router.post("/login", response_model_exclude_unset=True)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    mailer: MailerDep,
    settings: SettingsDep,
) -> LoginResponse:
    client = SessionClient(body.client.upper())
    result = await contract.login(
        session, mailer, body.email, body.password, client, _meta(request, settings), settings
    )
    if client == SessionClient.WEB:
        http.set_session_cookie(response, result.session_token, settings)  # never in the body
        return LoginResponse(user=result.user)
    return LoginResponse(user=result.user, token=result.session_token, expires_at=result.expires_at)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    auth_user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> None:
    await contract.logout(session, auth_user, _meta(request, settings))
    http.clear_session_cookie(response, settings)


@router.get("/me")
async def me(auth_user: CurrentUser, session: SessionDep) -> UserInfo:
    user = await contract.get_user(session, auth_user.user_id)
    if user is None:
        raise NotAuthenticatedError("Authentication required")
    return user


@router.get("/sessions")
async def sessions(auth_user: CurrentUser, session: SessionDep) -> list[SessionInfo]:
    return await contract.list_sessions(session, auth_user)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_session(
    session_id: UUID,
    request: Request,
    auth_user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> None:
    await contract.revoke_session(session, auth_user, session_id, _meta(request, settings))


@router.post("/sessions/revoke-others")
async def revoke_other_sessions(
    request: Request, auth_user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> RevokedResponse:
    count = await contract.revoke_other_sessions(session, auth_user, _meta(request, settings))
    return RevokedResponse(revoked=count)


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    mailer: MailerDep,
    factory: FactoryDep,
    settings: SettingsDep,
) -> StatusResponse:
    meta = _meta(request, settings)
    pending = await contract.forgot_password(session, body.email, meta, settings)
    if pending is not None:
        background.add_task(_send_after_response, mailer, factory, pending, meta)
    return StatusResponse()


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    body: ResetPasswordRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> None:
    await contract.reset_password(session, body.token, body.new_password, _meta(request, settings))
    http.clear_session_cookie(response, settings)  # every session is revoked, this one too


@router.post("/password/change", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    auth_user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> None:
    await contract.change_password(
        session,
        auth_user,
        body.current_password,
        body.new_password,
        _meta(request, settings),
        settings,
    )
