"""Removes secrets and oversized values from data before it is stored or logged.

Used for execution event payloads and, later, structured logs. Keys are matched by
name, so callers must not hide secrets under innocent names.
"""

from pydantic import JsonValue

REDACTED = "[redacted]"
MAX_STRING_LENGTH = 1000

_SECRET_KEYS = frozenset(
    {"authorization", "api_key", "apikey", "x-api-key", "cookie", "set-cookie"}
)
_SECRET_PARTS = ("password", "secret")


def _is_secret_key(key: str) -> bool:
    normalized = key.lower()
    return (
        normalized in _SECRET_KEYS
        or normalized.endswith(("token", "api_key"))  # "access_token", not "input_tokens"
        or any(part in normalized for part in _SECRET_PARTS)
    )


def sanitize(payload: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """A copy of ``payload`` with secret keys redacted and long strings truncated."""
    return {key: REDACTED if _is_secret_key(key) else _clean(item) for key, item in payload.items()}


def _clean(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return sanitize(value)
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, str) and len(value) > MAX_STRING_LENGTH:
        return value[:MAX_STRING_LENGTH] + "… [truncated]"
    return value
