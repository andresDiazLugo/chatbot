"""The page fetcher: only the chatbot's own origins, never an internal address."""

import asyncio
from collections.abc import Callable

import httpx
import pytest

from app.chatbot.knowledge.fetcher import (
    FetchedPage,
    FetchError,
    fetch_page,
    is_public_address,
    normalize_page_url,
)

ORIGIN = "https://allowed.example.com"
OTHER_ALLOWED = "https://www.allowed.example.com"
PUBLIC_IP = "93.184.216.34"
Handler = Callable[[httpx.Request], httpx.Response | None]


class Fakes:
    """A resolver and a transport that record what the fetcher does."""

    def __init__(
        self, handler: Handler | None = None, addresses: dict[str, list[str]] | None = None
    ):
        self.resolved: list[tuple[str, int]] = []
        self.requests: list[httpx.Request] = []
        self._handler = handler
        self._addresses = addresses or {}

    async def resolver(self, host: str, port: int) -> list[str]:
        self.resolved.append((host, port))
        return self._addresses.get(host, [PUBLIC_IP])

    def transport(self) -> httpx.MockTransport:
        async def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            answer = self._handler(request) if self._handler else None
            return answer or html("<p>hello</p>")

        return httpx.MockTransport(handle)


def html(
    body: str, content_type: str = "text/html; charset=utf-8", **headers: str
) -> httpx.Response:
    return httpx.Response(
        200, content=body.encode(), headers={"content-type": content_type, **headers}
    )


async def fetch(
    url: str,
    fakes: Fakes | None = None,
    *,
    allowed: tuple[str, ...] = (ORIGIN,),
    allow_loopback: bool = False,
    max_bytes: int = 10_000,
    timeout_seconds: float = 2.0,
    max_redirects: int = 3,
) -> FetchedPage:
    fakes = fakes or Fakes()
    return await fetch_page(
        url,
        allowed,
        allow_loopback=allow_loopback,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        resolver=fakes.resolver,
        transport=fakes.transport(),
    )


async def refused(url: str, code: str, fakes: Fakes | None = None, **options: object) -> Fakes:
    fakes = fakes or Fakes()
    with pytest.raises(FetchError) as error:
        await fetch(url, fakes, **options)  # type: ignore[arg-type]
    assert error.value.code == code
    return fakes


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test/x",
        "https://allowed.example.com@evil.test/",
        "https://allowed.example.com.evil.test/",
        "https://allowed.example.com:8443/",
        "http://allowed.example.com/",
        "ftp://allowed.example.com/",
        "https://user:pw@allowed.example.com/",
        "https://allowed.example.com\t.evil.test/",
        "https://allowed.example.com\n.evil.test/",
        "//allowed.example.com/",
        "allowed.example.com/page",
        "https://allowed.example.com/page with space",
        "",
    ],
)
async def test_an_origin_that_is_not_allowed_is_refused_before_any_lookup(url: str) -> None:
    fakes = await refused(url, "url_not_allowed")

    assert fakes.resolved == [] and fakes.requests == []


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
        "0.0.0.0", "224.0.0.1", "255.255.255.255", "192.0.2.1", "::1", "::", "fe80::1", "fc00::1",  # noqa: S104 (an address to refuse, not to bind)
        "ff02::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1", "64:ff9b::a00:1", "2002:a00:1::1",
    ],
)  # fmt: skip
async def test_a_host_resolving_to_an_internal_address_is_refused(address: str) -> None:
    fakes = Fakes(addresses={"allowed.example.com": [address]})

    await refused(f"{ORIGIN}/", "url_not_allowed", fakes)

    assert fakes.requests == []
    assert not is_public_address(address)


async def test_one_internal_address_among_public_ones_refuses_the_host() -> None:
    fakes = Fakes(addresses={"allowed.example.com": [PUBLIC_IP, "10.0.0.5"]})

    await refused(f"{ORIGIN}/", "url_not_allowed", fakes)


@pytest.mark.parametrize("address", [PUBLIC_IP, "2606:2800:220:1:248:1893:25c8:1946"])
def test_public_addresses_are_public(address: str) -> None:
    assert is_public_address(address)


async def test_loopback_is_allowed_only_when_asked_and_nothing_else_internal() -> None:
    local = Fakes(addresses={"allowed.example.com": ["127.0.0.1"]})
    page = await fetch(f"{ORIGIN}/", local, allow_loopback=True)
    assert page.body == b"<p>hello</p>"

    other = Fakes(addresses={"allowed.example.com": ["10.0.0.5"]})
    await refused(f"{ORIGIN}/", "url_not_allowed", other, allow_loopback=True)
    metadata = Fakes(addresses={"allowed.example.com": ["169.254.169.254"]})
    await refused(f"{ORIGIN}/", "url_not_allowed", metadata, allow_loopback=True)


async def test_the_connection_is_pinned_to_the_address_that_was_checked() -> None:
    fakes = Fakes()

    await fetch(f"{ORIGIN}/prices?lang=es#top", fakes)

    assert fakes.resolved == [("allowed.example.com", 443)]
    [request] = fakes.requests
    assert request.url.host == PUBLIC_IP
    assert request.headers["host"] == "allowed.example.com"
    assert request.url.path == "/prices" and request.url.query == b"lang=es"
    assert "cookie" not in request.headers and "authorization" not in request.headers
    assert request.headers["user-agent"].startswith("MicroHubBot/")


SECOND_IP = "93.184.216.35"
V6_IP = "2606:2800:220:1:248:1893:25c8:1946"


def unreachable(*dead: str, error: type[httpx.TransportError] = httpx.ConnectError) -> Handler:
    """A handler that refuses connections to the ``dead`` addresses and answers elsewhere."""

    def handler(request: httpx.Request) -> httpx.Response | None:
        if request.url.host in dead:
            raise error("connection refused", request=request)
        return None

    return handler


async def test_the_next_checked_address_is_tried_when_the_first_refuses() -> None:
    fakes = Fakes(unreachable(V6_IP), addresses={"allowed.example.com": [V6_IP, PUBLIC_IP]})

    page = await fetch(f"{ORIGIN}/prices", fakes)

    assert page.body == b"<p>hello</p>"
    assert [request.url.host for request in fakes.requests] == [V6_IP, PUBLIC_IP]
    assert fakes.resolved == [("allowed.example.com", 443)]
    for request in fakes.requests:  # every attempt keeps the Host header and the path
        assert request.headers["host"] == "allowed.example.com"
        assert request.url.path == "/prices"


async def test_the_next_address_is_tried_when_the_first_times_out() -> None:
    fakes = Fakes(
        unreachable(PUBLIC_IP, error=httpx.ConnectTimeout),
        addresses={"allowed.example.com": [PUBLIC_IP, SECOND_IP]},
    )

    page = await fetch(f"{ORIGIN}/", fakes)

    assert page.body == b"<p>hello</p>"
    assert [request.url.host for request in fakes.requests] == [PUBLIC_IP, SECOND_IP]


async def test_a_host_whose_addresses_all_refuse_is_a_failed_fetch() -> None:
    fakes = Fakes(
        unreachable(PUBLIC_IP, SECOND_IP),
        addresses={"allowed.example.com": [PUBLIC_IP, SECOND_IP]},
    )

    await refused(f"{ORIGIN}/", "fetch_failed", fakes)

    assert [request.url.host for request in fakes.requests] == [PUBLIC_IP, SECOND_IP]


async def test_an_http_answer_from_the_first_address_is_final() -> None:
    fakes = Fakes(
        lambda request: httpx.Response(500),
        addresses={"allowed.example.com": [PUBLIC_IP, SECOND_IP]},
    )

    await refused(f"{ORIGIN}/", "fetch_failed", fakes)

    assert [request.url.host for request in fakes.requests] == [PUBLIC_IP]


async def test_a_non_public_address_anywhere_in_the_list_is_refused_without_connecting() -> None:
    for addresses in (["10.0.0.5", PUBLIC_IP], [PUBLIC_IP, "10.0.0.5"], [PUBLIC_IP, "::1"]):
        fakes = Fakes(addresses={"allowed.example.com": addresses})

        await refused(f"{ORIGIN}/", "url_not_allowed", fakes)

        assert fakes.requests == []


async def test_loopback_addresses_are_all_tried_when_loopback_is_allowed() -> None:
    fakes = Fakes(unreachable("::1"), addresses={"allowed.example.com": ["::1", "127.0.0.1"]})

    page = await fetch(f"{ORIGIN}/", fakes, allow_loopback=True)

    assert page.body == b"<p>hello</p>"
    assert [request.url.host for request in fakes.requests] == ["::1", "127.0.0.1"]


async def test_a_redirect_is_followed_from_the_address_that_answered() -> None:
    def handler(request: httpx.Request) -> httpx.Response | None:
        if request.url.host == V6_IP:
            raise httpx.ConnectError("no route", request=request)
        if request.url.path == "/old":
            return httpx.Response(302, headers={"location": "/new"})
        return None

    fakes = Fakes(handler, addresses={"allowed.example.com": [V6_IP, PUBLIC_IP]})

    page = await fetch(f"{ORIGIN}/old", fakes)

    assert page.url == f"{ORIGIN}/new"
    assert fakes.resolved == [("allowed.example.com", 443)] * 2  # re-checked on each hop


async def test_the_overall_timeout_covers_every_attempt() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.04)
        raise httpx.ConnectError("no route", request=request)

    fakes = Fakes(addresses={"allowed.example.com": [PUBLIC_IP, SECOND_IP, "93.184.216.36"]})
    with pytest.raises(FetchError) as error:
        await fetch_page(
            f"{ORIGIN}/",
            (ORIGIN,),
            allow_loopback=False,
            timeout_seconds=0.06,
            max_bytes=1000,
            resolver=fakes.resolver,
            transport=httpx.MockTransport(slow),
        )
    assert error.value.code == "fetch_failed"


async def test_a_redirect_inside_the_allowed_origin_is_followed_and_checked_again() -> None:
    def handler(request: httpx.Request) -> httpx.Response | None:
        if request.url.path == "/old":
            return httpx.Response(
                301, headers={"location": "/new", "set-cookie": "session=secret; Path=/"}
            )
        return None

    fakes = Fakes(handler)

    page = await fetch(f"{ORIGIN}/old", fakes)

    assert page.url == f"{ORIGIN}/new"
    assert len(fakes.resolved) == 2  # every hop resolves and is checked again
    assert all("cookie" not in request.headers for request in fakes.requests)


async def test_a_redirect_to_another_allowed_origin_is_followed() -> None:
    fakes = Fakes(
        lambda request: (
            httpx.Response(302, headers={"location": f"{OTHER_ALLOWED}/page"})
            if request.headers["host"] == "allowed.example.com"
            else None
        )
    )

    page = await fetch(f"{ORIGIN}/", fakes, allowed=(ORIGIN, OTHER_ALLOWED))

    assert page.url == f"{OTHER_ALLOWED}/page"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.test/",
        "http://localhost/",
        "https://allowed.example.com@evil.test/",
        "ftp://allowed.example.com/",
    ],
)
async def test_a_redirect_to_another_site_is_refused(location: str) -> None:
    fakes = Fakes(lambda request: httpx.Response(302, headers={"location": location}))

    await refused(f"{ORIGIN}/", "url_not_allowed", fakes)

    assert len(fakes.requests) == 1


async def test_a_redirect_to_a_host_that_now_resolves_inside_is_refused() -> None:
    fakes = Fakes(
        lambda request: httpx.Response(302, headers={"location": f"{OTHER_ALLOWED}/"}),
        addresses={"www.allowed.example.com": ["10.0.0.5"]},
    )

    await refused(f"{ORIGIN}/", "url_not_allowed", fakes, allowed=(ORIGIN, OTHER_ALLOWED))

    assert len(fakes.requests) == 1


async def test_too_many_redirects_fail() -> None:
    fakes = Fakes(lambda request: httpx.Response(302, headers={"location": "/again"}))

    await refused(f"{ORIGIN}/", "fetch_failed", fakes, max_redirects=3)

    assert len(fakes.requests) == 4


async def test_a_body_over_the_limit_is_refused_whatever_content_length_says() -> None:
    liar = Fakes(lambda request: html("x" * 5000, **{"content-length": "10"}))
    await refused(f"{ORIGIN}/", "too_large", liar, max_bytes=1000)

    honest = Fakes(lambda request: html("x" * 5000))
    await refused(f"{ORIGIN}/", "too_large", honest, max_bytes=1000)

    page = await fetch(f"{ORIGIN}/", Fakes(lambda request: html("x" * 1000)), max_bytes=1000)
    assert len(page.body) == 1000


async def test_a_slow_response_is_a_failed_fetch() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1)
        return html("late")

    transport = httpx.MockTransport(slow)
    with pytest.raises(FetchError) as error:
        await fetch_page(
            f"{ORIGIN}/",
            (ORIGIN,),
            allow_loopback=False,
            timeout_seconds=0.05,
            max_bytes=1000,
            resolver=Fakes().resolver,
            transport=transport,
        )
    assert error.value.code == "fetch_failed"


@pytest.mark.parametrize("content_type", ["application/json", "image/png", "application/pdf", ""])
async def test_other_content_types_are_not_html(content_type: str) -> None:
    fakes = Fakes(lambda request: html("{}", content_type))

    await refused(f"{ORIGIN}/", "not_html", fakes)


@pytest.mark.parametrize("content_type", ["text/html", "text/html; charset=utf-8", "TEXT/PLAIN"])
async def test_html_and_plain_text_are_read(content_type: str) -> None:
    page = await fetch(f"{ORIGIN}/", Fakes(lambda request: html("ok", content_type)))

    assert page.body == b"ok" and page.content_type.startswith(content_type.lower().split(";")[0])


@pytest.mark.parametrize("status", [403, 404, 500])
async def test_an_error_status_is_a_failed_fetch(status: int) -> None:
    await refused(f"{ORIGIN}/", "fetch_failed", Fakes(lambda request: httpx.Response(status)))


async def test_a_dns_failure_is_a_failed_fetch() -> None:
    async def broken(host: str, port: int) -> list[str]:
        raise OSError("name resolution failed")

    with pytest.raises(FetchError) as error:
        await fetch_page(
            f"{ORIGIN}/",
            (ORIGIN,),
            allow_loopback=False,
            timeout_seconds=1,
            max_bytes=1000,
            resolver=broken,
            transport=Fakes().transport(),
        )
    assert error.value.code == "fetch_failed"


@pytest.mark.parametrize(
    "address",
    [
        "::7f00:1", "::a9fe:a9fe", "::10.0.0.1", "::ffff:0:7f00:1", "::ffff:0:a9fe:a9fe",
        "fec0::1", "192.88.99.1", "2001:20::1", "2001::1", "2001:db8::1", "3fff::1",
    ],
)  # fmt: skip
def test_ipv6_forms_that_can_embed_an_internal_address_are_not_public(address: str) -> None:
    assert not is_public_address(address)
    assert not is_public_address(address, allow_loopback=True)


@pytest.mark.parametrize("error", [UnicodeError("label too long"), httpx.InvalidURL("bad")])
async def test_odd_failures_are_a_failed_fetch_not_a_crash(error: Exception) -> None:
    async def broken(host: str, port: int) -> list[str]:
        raise error

    with pytest.raises(FetchError) as caught:
        await fetch_page(
            f"{ORIGIN}/",
            (ORIGIN,),
            allow_loopback=False,
            timeout_seconds=1,
            max_bytes=1000,
            resolver=broken,
            transport=Fakes().transport(),
        )
    assert caught.value.code == "fetch_failed"


async def test_a_compressed_answer_is_refused_before_it_is_inflated() -> None:
    fakes = Fakes(lambda request: html("x", **{"content-encoding": "gzip"}))

    await refused(f"{ORIGIN}/", "fetch_failed", fakes)


@pytest.mark.parametrize(
    ("header", "charset"),
    [
        ("text/html; charset=ISO-8859-1", "iso-8859-1"),
        ('text/html; charset="utf-8"', "utf-8"),
        ("text/html;charset=Windows-1252;x=y", "windows-1252"),
        ("text/html", None),
    ],
)
async def test_the_declared_charset_is_kept(header: str, charset: str | None) -> None:
    page = await fetch(f"{ORIGIN}/", Fakes(lambda request: html("ok", header)))

    assert page.charset == charset


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://ALLOWED.example.com/Prices?lang=es#top", f"{ORIGIN}/Prices?lang=es"),
        ("https://allowed.example.com:443/a", f"{ORIGIN}/a"),
        ("https://allowed.example.com", f"{ORIGIN}/"),
    ],
)
def test_a_page_url_is_normalized_on_an_allowed_origin(url: str, expected: str) -> None:
    assert normalize_page_url(url, (ORIGIN,)) == expected


@pytest.mark.parametrize("url", ["https://evil.test/", "http://allowed.example.com/", ""])
def test_a_page_url_off_the_allowed_origins_is_refused(url: str) -> None:
    with pytest.raises(FetchError) as error:
        normalize_page_url(url, (ORIGIN,))
    assert error.value.code == "url_not_allowed"
