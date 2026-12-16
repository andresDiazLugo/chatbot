"""Page rules: which rule applies to the page a visitor is on."""

import re
from collections.abc import Sequence
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from app.chatbot.widget.origin import normalize_origin
from app.chatbot.widget.settings import MAX_TRIGGERS, Trigger, short_text
from app.shared.contracts import Contract

MAX_RULES_PER_CHANNEL = 50
MAX_CONTEXT_CHARS = 4000


class PageRule(Contract):
    """What the widget does on the pages whose path matches ``url_pattern``.

    ``context`` stays on the server: the chatbot receives it as reference data and it is
    never part of the public configuration.
    """

    name: short_text(60, min_length=1)  # type: ignore[valid-type]
    url_pattern: short_text(200, min_length=1)  # type: ignore[valid-type]
    enabled: bool = True
    triggers: tuple[Trigger, ...] = Field(default=(), max_length=MAX_TRIGGERS)
    greeting: short_text(300) | None = None  # type: ignore[valid-type]
    suggested_questions: tuple[short_text(100, min_length=1), ...] = Field(  # type: ignore[valid-type]
        default=(), max_length=5
    )
    context: short_text(MAX_CONTEXT_CHARS) = ""  # type: ignore[valid-type]

    @field_validator("url_pattern")
    @classmethod
    def is_a_path_pattern(cls, value: str) -> str:
        if not value.startswith("/") or any(char in value for char in "?#"):
            raise ValueError("url_pattern must be a path starting with / (no query or fragment)")
        return value


def _strip_trailing_slash(path: str) -> str:
    return path if len(path) <= 1 else path.rstrip("/") or "/"


def _compile(pattern: str) -> re.Pattern[str]:
    parts = re.split(r"(\*\*|\*)", _strip_trailing_slash(pattern))
    regex = "".join(
        ".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part) for part in parts
    )
    return re.compile(regex)


def match_page_rule[R: PageRule](
    rules: Sequence[R], url: str, allowed_origins: Sequence[str]
) -> R | None:
    """The first rule whose pattern matches ``url``'s path, or ``None``.

    A URL whose origin is not one of ``allowed_origins`` matches nothing: the visitor's
    browser sends it, so it is not trusted to name another site's pages.
    """
    try:
        parts = urlsplit(url)
        origin = normalize_origin(f"{parts.scheme}://{parts.netloc}")
    except ValueError:
        return None
    if origin is None or origin not in allowed_origins:
        return None
    path = _strip_trailing_slash(parts.path or "/")
    return next((rule for rule in rules if _compile(rule.url_pattern).fullmatch(path)), None)
