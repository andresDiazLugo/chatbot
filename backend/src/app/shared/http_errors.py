"""HTTP error shape for request validation.

FastAPI's default 422 echoes each error's ``input``: that repeats passwords and tokens
from the request, and it crashes (500) when the input holds characters that cannot be
encoded, such as a lone surrogate. This handler keeps the ``detail`` list and drops both
the ``input`` and the ``ctx`` of every error.
"""

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    del request
    if not isinstance(exc, RequestValidationError):
        raise exc
    detail = [
        {"type": error["type"], "loc": list(error["loc"]), "msg": error["msg"]}
        for error in exc.errors()
    ]
    return JSONResponse({"detail": detail}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)
