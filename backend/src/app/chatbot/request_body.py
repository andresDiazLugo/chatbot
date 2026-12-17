"""Read a JSON request body with a size cap, for the admin routers.

The contracts are strict (a list becomes a tuple, a string an enum only that way), so the
body is parsed from JSON text rather than from FastAPI's decoded dict. Errors never echo
the input.
"""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError

from app.shared.errors import AppError


class BodyTooLargeError(AppError):
    code = "body_too_large"


def validation_failure(error: ValidationError) -> RequestValidationError:
    """The ``422`` for a failed validation: the type, place and message of each error, never
    the input."""
    errors = [
        {"type": e["type"], "loc": ("body", *e["loc"]), "msg": e["msg"]} for e in error.errors()
    ]
    return RequestValidationError(errors)


async def read_json[ModelT: BaseModel](
    request: Request, model: type[ModelT], max_bytes: int
) -> ModelT:
    size = request.headers.get("content-length")
    if size is not None and size.isdigit() and int(size) > max_bytes:
        raise BodyTooLargeError("The request is too large")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > max_bytes:
            raise BodyTooLargeError("The request is too large")
    try:
        return model.model_validate_json(bytes(raw))
    except ValidationError as error:
        raise validation_failure(error) from error
