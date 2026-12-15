"""Logging setup: one line per record, secrets redacted, and a request ID on every line.

Staging and production write JSON lines; local and test write readable text. Extra
fields (``logger.info("...", extra={...})``) pass through ``shared.redaction``, and
bearer tokens inside messages are masked. Redaction is a safety net, not permission to
log secrets: never pass credentials to a logger.
"""

import json
import logging
import re
import secrets
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from pydantic import JsonValue
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.shared.redaction import REDACTED, sanitize

REQUEST_ID_HEADER = "x-request-id"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+")

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# Attributes every LogRecord has; anything else came from ``extra``.
_STANDARD_ATTRIBUTES = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


def current_request_id() -> str | None:
    return _request_id.get()


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id.get()
        return True


def _message(record: logging.LogRecord) -> str:
    return _BEARER.sub(rf"\1 {REDACTED}", record.getMessage())


def _extra(record: logging.LogRecord) -> dict[str, JsonValue]:
    fields: dict[str, Any] = {
        key: value
        for key, value in vars(record).items()
        if key not in _STANDARD_ATTRIBUTES and key != "request_id"
    }
    # Round-trip through JSON so any value becomes JSON-compatible before redaction.
    safe: dict[str, JsonValue] = json.loads(json.dumps(fields, default=str))
    return sanitize(safe)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _message(record),
            "request_id": getattr(record, "request_id", None),
            **_extra(record),
        }
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False)


class ReadableFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        time = datetime.fromtimestamp(record.created, UTC).strftime("%H:%M:%S")
        request_id = getattr(record, "request_id", None) or "-"
        extra = _extra(record)
        line = f"{time} {record.levelname:<8} {record.name} [{request_id}] {_message(record)}"
        if extra:
            line += " " + json.dumps(extra, ensure_ascii=False)
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def configure_logging(*, json_output: bool, level: str = "INFO") -> None:
    """Replace the root handlers with one stderr handler using our formatter."""
    handler = logging.StreamHandler()
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(JsonFormatter() if json_output else ReadableFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True


class RequestIdMiddleware:
    """Give every HTTP request an ID, kept from ``X-Request-ID`` when it is safe."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(REQUEST_ID_HEADER.encode(), b"").decode("latin-1")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else secrets.token_hex(8)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        token = _request_id.set(request_id)
        try:
            await self.app(scope, receive, send_with_id)
        finally:
            _request_id.reset(token)
