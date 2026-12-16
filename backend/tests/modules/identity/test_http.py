"""Pure parts of the HTTP layer: cookie attributes per environment and the client IP rule."""

from typing import Any

from fastapi import Response
from starlette.requests import Request

from app.config import Settings, get_settings
from app.modules.identity import http


def _settings(**changes: Any) -> Settings:
    return get_settings().model_copy(update=changes)


def _request(peer: str, forwarded_for: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded_for.encode())] if forwarded_for else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


def test_production_cookie_is_host_prefixed_and_secure() -> None:
    settings = _settings(environment="production")
    response = Response()

    http.set_session_cookie(response, "mhs_abc", settings)

    assert http.cookie_name(settings) == "__Host-mh_session"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-mh_session=mhs_abc")
    assert "Secure" in cookie
    assert "HttpOnly" in cookie
    assert "Path=/" in cookie
    assert "Domain" not in cookie


def test_forwarded_for_is_ignored_from_untrusted_peer() -> None:
    settings = _settings(trusted_proxy_ips=["10.0.0.1"])

    assert http.client_ip(_request("203.0.113.9", "1.2.3.4"), settings) == "203.0.113.9"
    assert http.client_ip(_request("203.0.113.9"), _settings()) == "203.0.113.9"


def test_forwarded_for_uses_rightmost_untrusted_from_trusted_proxy() -> None:
    settings = _settings(trusted_proxy_ips=["10.0.0.1", "10.0.0.2"])
    request = _request("10.0.0.1", "9.9.9.9, 198.51.100.7, 10.0.0.2")

    assert http.client_ip(request, settings) == "198.51.100.7"
    assert http.client_ip(_request("10.0.0.1"), settings) == "10.0.0.1"
