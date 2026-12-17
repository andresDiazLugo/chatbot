"""Read a JSON request body with a size cap, for the admin routers.

The contracts are strict (a list becomes a tuple, a string an enum only that way), so the
body is parsed from JSON text rather than from FastAPI's decoded dict. Errors never echo
the input.
"""

from typing import Any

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


# ----------------------------------------------------------------- the contract of a body
# The body is read by hand, so FastAPI cannot see it. A route declares it with
# ``openapi_extra=json_body(Model)`` and the schema of the model, with the models it uses, is
# added to the document by ``add_body_schemas``.

_BODIES: dict[str, type[BaseModel]] = {}
_SCHEMAS = "#/components/schemas/"


def json_body(model: type[BaseModel]) -> dict[str, Any]:
    """The ``openapi_extra`` of a route whose JSON body is ``model``."""
    name = model.__name__
    if _BODIES.setdefault(name, model) is not model:
        raise ValueError(f"Two request body models are called {name}")
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": f"{_SCHEMAS}{name}"}}},
        }
    }


def _rename(node: Any, names: dict[str, str]) -> Any:
    """``node`` with every reference to a schema in ``names`` pointing at its new name."""
    if isinstance(node, dict):
        return {
            key: (
                _SCHEMAS + names.get(value.removeprefix(_SCHEMAS), value.removeprefix(_SCHEMAS))
                if key == "$ref" and isinstance(value, str) and value.startswith(_SCHEMAS)
                else _rename(value, names)
            )
            for key, value in node.items()
        }
    if isinstance(node, list):
        return [_rename(item, names) for item in node]
    return node


def add_body_schemas(openapi: dict[str, Any]) -> dict[str, Any]:
    """Add the schemas of the declared bodies, and of the models inside them, to the document.

    A response may already publish a model with the same name but a slightly different schema
    (for example, a default value written differently). FastAPI names the request side
    ``<Model>-Input`` in that case, and so does this.
    """
    schemas: dict[str, Any] = openapi.setdefault("components", {}).setdefault("schemas", {})
    wanted: dict[str, Any] = {}
    for name, model in _BODIES.items():
        schema = model.model_json_schema(ref_template=f"{_SCHEMAS}{{model}}", mode="validation")
        nested = schema.pop("$defs", {})
        for key, value in {**nested, name: schema}.items():
            if wanted.setdefault(key, value) != value:
                raise ValueError(f"Two request body schemas are called {key}")
    names: dict[str, str] = {}
    changed = True
    while changed:  # a renamed model renames the models that point at it, so repeat
        changed = False
        for key, value in wanted.items():
            existing = schemas.get(names.get(key, key))
            if key not in names and existing is not None and existing != _rename(value, names):
                names[key] = f"{key}-Input"
                changed = True
    for key, value in wanted.items():
        final = names.get(key, key)
        if schemas.setdefault(final, _rename(value, names)) != _rename(value, names):
            raise ValueError(f"Schema {final} differs between the API and a request body")
    for path in openapi.get("paths", {}).values():
        for operation in path.values():
            content = operation.get("requestBody", {}).get("content", {}).get("application/json")
            if content is not None:
                content["schema"] = _rename(content["schema"], names)
    return openapi
