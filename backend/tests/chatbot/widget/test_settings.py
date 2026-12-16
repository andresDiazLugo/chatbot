import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.chatbot.widget.origin import normalize_origin
from app.chatbot.widget.pages import PageRule
from app.chatbot.widget.settings import DEFAULT_SETTINGS, WidgetSettings, parse_settings


def _dump() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(DEFAULT_SETTINGS.model_dump_json())
    return data


def _with(path: list[str], value: object) -> dict[str, Any]:
    data = _dump()
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return data


def test_default_settings_round_trip() -> None:
    assert parse_settings(_dump()) == DEFAULT_SETTINGS
    assert isinstance(DEFAULT_SETTINGS, WidgetSettings)
    assert DEFAULT_SETTINGS.behavior.activation == "ALWAYS"
    assert DEFAULT_SETTINGS.behavior.daily_message_cap == 500


@pytest.mark.parametrize("color", ["red", "#FFF", "#GGGGGG", "#12345678", "rgb(0,0,0)", ""])
def test_rejects_bad_color(color: str) -> None:
    with pytest.raises(ValidationError):
        parse_settings(_with(["appearance", "colors", "primary"], color))


def test_accepts_hex_colors() -> None:
    parse_settings(_with(["appearance", "colors", "primary"], "#1e6fd9"))


@pytest.mark.parametrize(
    "icon",
    [
        {"kind": "URL", "url": "http://example.com/a.png"},
        {"kind": "URL", "url": "javascript:alert(1)"},
        {"kind": "URL", "url": "https://example.com/" + "a" * 500},
        {"kind": "PRESET", "name": "does-not-exist"},
        {"kind": "FILE", "name": "x"},
    ],
)
def test_rejects_bad_icon(icon: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        parse_settings(_with(["appearance", "launcher", "icon"], icon))


def test_accepts_https_icon_and_known_preset() -> None:
    parse_settings(
        _with(["appearance", "launcher", "icon"], {"kind": "URL", "url": "https://e.com/i.png"})
    )
    parse_settings(_with(["appearance", "launcher", "icon"], {"kind": "PRESET", "name": "chat-1"}))


def test_rejects_unknown_field_and_unknown_enum() -> None:
    with pytest.raises(ValidationError):
        parse_settings({**_dump(), "extra": 1})
    with pytest.raises(ValidationError):
        parse_settings(_with(["appearance", "launcher", "shape"], "TRIANGLE"))
    with pytest.raises(ValidationError):
        parse_settings(_with(["appearance", "font"], "Comic Sans"))


def test_rejects_oversized_settings() -> None:
    data = _with(["behavior", "triggers"], [])
    data["appearance"]["window"]["welcome_message"] = "x" * 20000
    with pytest.raises(ValidationError):
        parse_settings(data)


@pytest.mark.parametrize("bad", ["a\x00b", "a\udcffb"])
def test_rejects_nul_and_surrogate_in_texts(bad: str) -> None:
    with pytest.raises(ValidationError):
        parse_settings(_with(["appearance", "window", "title"], bad))
    with pytest.raises(ValidationError):
        PageRule(name="r", url_pattern="/x", context=bad)


def test_more_than_5_triggers_rejected() -> None:
    trigger = {"event": "TIME_ON_PAGE", "seconds": 5, "action": "SHOW_LAUNCHER"}
    parse_settings(_with(["behavior", "triggers"], [trigger] * 5))
    with pytest.raises(ValidationError):
        parse_settings(_with(["behavior", "triggers"], [trigger] * 6))


@pytest.mark.parametrize(
    "trigger",
    [
        {"event": "TIME_ON_PAGE", "seconds": 0, "action": "SHOW_LAUNCHER"},
        {"event": "TIME_ON_PAGE", "seconds": 601, "action": "SHOW_LAUNCHER"},
        {"event": "SCROLL", "percent": 101, "action": "OPEN_CHAT"},
        {"event": "CLICK", "selector": "", "action": "OPEN_CHAT"},
        {"event": "CLICK", "selector": "img", "action": "SHOW_TEASER"},  # teaser without text
        {"event": "HOVER", "action": "OPEN_CHAT"},
    ],
)
def test_rejects_bad_trigger(trigger: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        parse_settings(_with(["behavior", "triggers"], [trigger]))


def test_accepts_every_trigger_kind() -> None:
    triggers = [
        {"event": "CLICK", "selector": "img.hero", "action": "OPEN_CHAT"},
        {"event": "TIME_ON_PAGE", "seconds": 30, "action": "SHOW_TEASER", "teaser_text": "Hi!"},
        {"event": "SCROLL", "percent": 50, "action": "SHOW_LAUNCHER"},
        {"event": "EXIT_INTENT", "action": "OPEN_CHAT"},
    ]
    parse_settings(_with(["behavior", "triggers"], triggers))


def test_page_rule_limits() -> None:
    with pytest.raises(ValidationError):
        PageRule(name="r", url_pattern="services")  # must start with /
    with pytest.raises(ValidationError):
        PageRule(name="r", url_pattern="/a?b=1")
    with pytest.raises(ValidationError):
        PageRule(name="r", url_pattern="/x", context="x" * 4001)
    with pytest.raises(ValidationError):
        PageRule(name="r", url_pattern="/x", suggested_questions=("q",) * 6)
    PageRule(name="r", url_pattern="/x", context="x" * 4000)


@pytest.mark.parametrize(
    "value",
    [
        "https://a\x00.com",
        "https://a\x01.com",
        "https://shop.example.com\n",
        " https://shop.example.com",
        "https://sh op.example.com",
        "https://sh\top.example.com",
        "https://shöp.example.com",
        "https://shop_.example.com/",
        "https://-shop.example.com",
    ],
)
def test_origin_with_control_or_odd_characters_is_refused(value: str) -> None:
    assert normalize_origin(value) is None


def test_ipv6_and_punycode_origins_still_work() -> None:
    assert normalize_origin("http://[::1]:5500") == "http://[::1]:5500"
    assert normalize_origin("https://xn--shp-example.com") == "https://xn--shp-example.com"
