import json
from pathlib import Path

import pytest

from app.chatbot.widget.origin import normalize_origin
from app.chatbot.widget.pages import PageRule, match_page_rule

VECTORS = json.loads(
    (Path(__file__).parents[4] / "widget" / "test-vectors" / "page-patterns.json").read_text()
)["cases"]
ORIGINS = ["https://shop.example.com", "http://localhost:5500"]


def _rule(pattern: str, name: str = "r") -> PageRule:
    return PageRule(name=name, url_pattern=pattern)


@pytest.mark.parametrize("case", VECTORS, ids=[c["name"] for c in VECTORS])
def test_page_patterns_match_vectors(case: dict[str, object]) -> None:
    rule = _rule(str(case["pattern"]))
    url = f"https://shop.example.com{case['path']}?q=1#frag"
    assert (match_page_rule([rule], url, ORIGINS) is rule) is case["match"]


def test_first_matching_rule_wins() -> None:
    specific, general = _rule("/blog/news", "specific"), _rule("/blog/**", "general")
    assert (
        match_page_rule([specific, general], "https://shop.example.com/blog/news", ORIGINS)
        is specific
    )
    assert (
        match_page_rule([specific, general], "https://shop.example.com/blog/x", ORIGINS) is general
    )


def test_no_rule_matches_returns_none() -> None:
    assert match_page_rule([_rule("/a")], "https://shop.example.com/b", ORIGINS) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://shop.example.com.evil.test/services",
        "https://evil.test/services",
        "https://shop.example.com@evil.test/services",
        "http://shop.example.com/services",
        "https://shop.example.com:8443/services",
        "javascript:alert(1)",
        "not a url",
        "",
    ],
)
def test_url_outside_allowed_origins_matches_nothing(url: str) -> None:
    assert match_page_rule([_rule("/services"), _rule("/**")], url, ORIGINS) is None


def test_default_port_and_host_case_are_normalized() -> None:
    rule = _rule("/services")
    assert match_page_rule([rule], "https://SHOP.example.com:443/services", ORIGINS) is rule


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://shop.example.com", "https://shop.example.com"),
        ("HTTPS://Shop.Example.com:443", "https://shop.example.com"),
        ("http://localhost:5500", "http://localhost:5500"),
        ("https://x.com/", None),
        ("https://x.com/path", None),
        ("https://*.x.com", None),
        ("https://user@x.com", None),
        ("ftp://x.com", None),
        ("x.com", None),
        ("https://x.com?q=1", None),
        ("", None),
    ],
)
def test_normalize_origin(value: str, expected: str | None) -> None:
    assert normalize_origin(value) == expected


def test_many_double_stars_do_not_blow_up() -> None:
    import time

    rule = _rule("/**/**/**/**/**/**/**/x")
    url = "https://shop.example.com/" + "a/" * 240 + "y"
    started = time.monotonic()
    assert match_page_rule([rule], url, ORIGINS) is None
    assert time.monotonic() - started < 1.0
    assert match_page_rule([rule], "https://shop.example.com/a/b/c/d/e/f/g/x", ORIGINS) is rule
