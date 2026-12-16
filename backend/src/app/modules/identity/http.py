"""HTTP plumbing for authentication: cookie, client IP, CSRF check and the auth dependency."""

import hmac
import ipaddress
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.modules.identity import contract
from app.modules.identity.auth import SESSION_ABSOLUTE_LIFETIME
from app.modules.identity.contract import (
    AuthenticatedUser,
    EmailNotVerifiedError,
    InvalidCredentialsError,
    InvalidOrExpiredTokenError,
    NotAuthenticatedError,
    OriginNotAllowedError,
    RequestMeta,
    SessionNotFoundError,
    TooManyAttemptsError,
)
from app.modules.identity.passwords import WeakPasswordError
from app.shared.database import get_session
from app.shared.errors import AppError

_COOKIE = "mh_session"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_SAMESITE: Literal["lax"] = "lax"

STATUS_BY_CODE: dict[str, int] = {
    InvalidCredentialsError.code: 401,
    NotAuthenticatedError.code: 401,
    EmailNotVerifiedError.code: 403,
    OriginNotAllowedError.code: 403,
    TooManyAttemptsError.code: 429,
    InvalidOrExpiredTokenError.code: 400,
    SessionNotFoundError.code: 404,
    WeakPasswordError.code: 422,
}


# ------------------------------------------------------------------------ cookie


def _hardened(settings: Settings) -> bool:
    """``staging`` and ``production`` always use the ``__Host-`` cookie with ``Secure``."""
    return settings.environment in ("staging", "production")


def cookie_name(settings: Settings) -> str:
    return f"__Host-{_COOKIE}" if _hardened(settings) else _COOKIE


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        cookie_name(settings),
        token,
        max_age=int(SESSION_ABSOLUTE_LIFETIME.total_seconds()),
        path="/",
        secure=_hardened(settings),
        httponly=True,
        samesite=_SAMESITE,
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        cookie_name(settings),
        path="/",
        secure=_hardened(settings),
        httponly=True,
        samesite=_SAMESITE,
    )


# --------------------------------------------------------------------- client IP


def _trusted(address: str, networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


def client_ip(request: Request, settings: Settings) -> str | None:
    """The socket peer, or behind a trusted proxy the rightmost untrusted forwarded address.

    A forwarded header from any other peer is ignored: trusting it would let anyone dodge
    the IP limits.
    """
    if request.client is None:
        return None
    peer = request.client.host
    networks = []
    for entry in settings.trusted_proxy_ips:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    if not _trusted(peer, networks):
        return peer
    forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
    for part in reversed([item.strip() for item in forwarded.split(",")]):
        if not part or _trusted(part, networks):
            continue
        try:
            ipaddress.ip_address(part)
        except ValueError:
            return peer  # garbage in the header: do not trust any of it
        return part
    return peer


def request_meta(request: Request, settings: Settings) -> RequestMeta:
    return RequestMeta(
        ip_address=client_ip(request, settings), user_agent=request.headers.get("user-agent")
    )


# ------------------------------------------------------------------------- CSRF


def _check_origin(request: Request, settings: Settings) -> None:
    """``Origin``, or ``Referer`` when it is missing, must be one of ``WEB_ORIGINS``."""
    allowed = {origin.rstrip("/") for origin in settings.web_origins}
    origin = request.headers.get("origin")
    if origin is None:
        referer = request.headers.get("referer")
        if referer is not None:
            parts = urlsplit(referer)
            origin = f"{parts.scheme}://{parts.netloc}"
    if origin is None or origin not in allowed:
        raise OriginNotAllowedError("Origin not allowed")


def _bearer(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    value = value.strip()
    return value if scheme.lower() == "bearer" and value else None


async def require_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedUser:
    bearer = _bearer(request)
    cookie = request.cookies.get(cookie_name(settings))
    if bearer is not None and cookie is not None and not hmac.compare_digest(bearer, cookie):
        raise NotAuthenticatedError("Authentication required")
    token = bearer or cookie
    if token is None:
        raise NotAuthenticatedError("Authentication required")
    if bearer is None and request.method not in _SAFE_METHODS:
        _check_origin(request, settings)  # cookie requests only: a bearer is never automatic
    user = await contract.authenticate(session, token, settings)
    if user is None:
        raise NotAuthenticatedError("Authentication required")
    return user


# ------------------------------------------------------------------ error bodies


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    del request
    if not isinstance(exc, AppError):
        raise exc
    headers = {}
    if isinstance(exc, TooManyAttemptsError):
        headers["Retry-After"] = str(max(1, exc.retry_after_seconds))
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}},
        status_code=STATUS_BY_CODE[exc.code],
        headers=headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    """``{"error": {"code", "message"}}`` for the errors this module raises over HTTP."""
    for error_class in (
        InvalidCredentialsError,
        NotAuthenticatedError,
        EmailNotVerifiedError,
        OriginNotAllowedError,
        TooManyAttemptsError,
        InvalidOrExpiredTokenError,
        SessionNotFoundError,
        WeakPasswordError,
    ):
        app.add_exception_handler(error_class, app_error_handler)
