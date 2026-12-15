import json
import logging
import sys

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.shared.logging import (
    REQUEST_ID_HEADER,
    JsonFormatter,
    ReadableFormatter,
    RequestIdFilter,
    RequestIdMiddleware,
    current_request_id,
)
from app.shared.redaction import REDACTED


def make_record(message: str, *args: object, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, message, args, None)
    for key, value in extra.items():
        setattr(record, key, value)
    RequestIdFilter().filter(record)
    return record


def test_json_lines_carry_level_logger_message_and_extra_fields() -> None:
    line = JsonFormatter().format(make_record("Reply sent to %s", "conv-1", channel="WHATSAPP"))

    data = json.loads(line)
    assert data["level"] == "INFO"
    assert data["logger"] == "app.test"
    assert data["message"] == "Reply sent to conv-1"
    assert data["channel"] == "WHATSAPP"
    assert data["request_id"] is None
    assert "time" in data


def test_sensitive_extra_fields_are_redacted() -> None:
    line = JsonFormatter().format(
        make_record("Calling provider", access_token="abc", headers={"Authorization": "x"})
    )

    data = json.loads(line)
    assert data["access_token"] == REDACTED
    assert data["headers"] == {"Authorization": REDACTED}


def test_bearer_tokens_in_messages_are_redacted() -> None:
    line = JsonFormatter().format(make_record("Header was Bearer abc.def-123"))

    assert "abc.def-123" not in line
    assert json.loads(line)["message"] == f"Header was Bearer {REDACTED}"


def test_exceptions_are_included() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        record = make_record("Failed")
        record.exc_info = sys.exc_info()

    data = json.loads(JsonFormatter().format(record))

    assert "ValueError: boom" in data["exception"]


def test_readable_format_shows_level_logger_request_id_and_hides_secrets() -> None:
    line = ReadableFormatter().format(make_record("Hello", access_token="abc"))

    assert "[-]" in line  # no request in progress
    assert "INFO" in line
    assert "app.test" in line
    assert "Hello" in line
    assert "abc" not in line


def app_reporting_request_id() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.get("/id")
    async def request_id() -> dict[str, str | None]:
        return {"request_id": current_request_id()}

    return app


@pytest.fixture
async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app_reporting_request_id()), base_url="http://t")


async def test_every_request_gets_an_id(client: AsyncClient) -> None:
    response = await client.get("/id")

    request_id = response.headers[REQUEST_ID_HEADER]
    assert request_id
    assert response.json() == {"request_id": request_id}
    assert current_request_id() is None  # not leaked outside the request


async def test_a_valid_incoming_id_is_kept(client: AsyncClient) -> None:
    response = await client.get("/id", headers={REQUEST_ID_HEADER: "abc-123_DEF"})

    assert response.headers[REQUEST_ID_HEADER] == "abc-123_DEF"


@pytest.mark.parametrize("bad", ["x" * 200, "has spaces", "semi;colon", "<script>"])
async def test_an_invalid_incoming_id_is_replaced(client: AsyncClient, bad: str) -> None:
    response = await client.get("/id", headers={REQUEST_ID_HEADER: bad})

    assert response.headers[REQUEST_ID_HEADER] != bad
