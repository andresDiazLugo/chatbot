"""HTTP plumbing of the public widget API: errors that carry CORS, preflights, bodies.

The widget runs on the tenant's own site, so ``/widget/v1`` answers CORS per channel: an
answer allows only the origin that the channel lists. Errors carry the same header once
the origin has been verified, so the script can read a ``429`` and its ``Retry-After``.
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError

from app.chatbot.widget.origin import normalize_origin

PREFIX = "/widget/v1"
MAX_BODY_BYTES = 8 * 1024


class WidgetHttpError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        origin: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.origin = origin  # set once verified: only then may the response be read
        self.headers = headers or {}


def cors_headers(origin: str | None) -> dict[str, str]:
    return (
        {"Access-Control-Allow-Origin": origin, "Vary": "Origin"} if origin else {"Vary": "Origin"}
    )


def json_response(
    data: Any, origin: str | None, status: int = 200, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        data, status_code=status, headers={**cors_headers(origin), **(headers or {})}
    )


def _error_response(_: Request, error: Exception) -> Response:
    if not isinstance(error, WidgetHttpError):
        raise error
    body = {"error": {"code": error.code, "message": error.message}}
    return json_response(body, error.origin, error.status, error.headers)


def preflight(request: Request) -> Response:
    """Answer a preflight for any origin that looks like one.

    A preflight carries no key, so it cannot be checked against a channel. It grants
    nothing by itself: the real request is checked, and only an allowed origin gets a
    response it can read.
    """
    origin = normalize_origin(request.headers.get("origin", ""))
    if origin is None:
        return Response(status_code=403)
    return Response(
        status_code=204,
        headers={
            **cors_headers(origin),
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization, If-None-Match",
            "Access-Control-Max-Age": "600",
        },
    )


class ApiCorsMiddleware(CORSMiddleware):
    """The dashboard's CORS for everything except ``/widget/v1``, which has its own."""

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"].startswith(PREFIX):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(WidgetHttpError, _error_response)


async def read_json[ModelT: BaseModel](
    request: Request, model: type[ModelT], *, origin: str | None = None
) -> ModelT:
    """The request body as ``model``, read with a size cap. Never echoes the input."""
    size = request.headers.get("content-length")
    if size is not None and size.isdigit() and int(size) > MAX_BODY_BYTES:
        raise WidgetHttpError(413, "body_too_large", "The request is too large", origin=origin)
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_BODY_BYTES:
            raise WidgetHttpError(413, "body_too_large", "The request is too large", origin=origin)
    try:
        return model.model_validate_json(bytes(raw))
    except ValidationError as error:
        raise WidgetHttpError(
            422, "invalid_request", "The request body is not valid", origin=origin
        ) from error
