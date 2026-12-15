from pydantic import JsonValue

from app.shared.redaction import REDACTED, sanitize


def test_secret_keys_are_redacted_at_any_depth() -> None:
    payload: dict[str, JsonValue] = {
        "Authorization": "Bearer abc",
        "nested": {"api_key": "k", "items": [{"password": "p", "name": "ok"}]},
        "access_token": "t",
        "client_secret": "s",
    }

    assert sanitize(payload) == {
        "Authorization": REDACTED,
        "nested": {"api_key": REDACTED, "items": [{"password": REDACTED, "name": "ok"}]},
        "access_token": REDACTED,
        "client_secret": REDACTED,
    }


def test_ordinary_values_are_kept() -> None:
    payload: dict[str, JsonValue] = {
        "route": "GREETING",
        "input_tokens": 12,
        "ok": True,
        "missing": None,
        "ratio": 0.5,
    }

    assert sanitize(payload) == payload


def test_long_strings_are_truncated() -> None:
    sanitized = sanitize({"text": "x" * 5000})

    assert isinstance(sanitized["text"], str)
    assert len(sanitized["text"]) < 1100
    assert sanitized["text"].endswith("[truncated]")


def test_input_is_not_modified() -> None:
    payload: dict[str, JsonValue] = {"token": "t"}

    sanitize(payload)

    assert payload == {"token": "t"}
