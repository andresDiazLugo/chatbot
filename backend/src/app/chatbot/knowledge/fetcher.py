"""Download one page of the tenant's own site, and nothing else.

The URL comes from a person and the page from the internet, so this is the one place of the
analyzer that can be turned against our own network. Rules, all enforced here in code:

* the page's origin must be one the chatbot's web channels already allow (exact match);
* the host is resolved once per hop, every address must be public, and each connection goes
  to one of those checked addresses, so a second lookup cannot swap it for an internal one
  (DNS rebinding). If an address cannot be connected to, the next checked one is tried;
* redirects are followed by hand and every hop passes the same checks;
* a total time limit, a byte limit counted while streaming, and only HTML or plain text;
* no cookies and no credentials are ever sent.
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.chatbot.widget.origin import normalize_origin
from app.shared.errors import AppError

MAX_URL_CHARS = 500
USER_AGENT = "MicroHubBot/0.1 (page analyzer for the site's owner)"
ACCEPTED_TYPES = frozenset({"text/html", "text/plain"})
_CHARSET = re.compile(r"charset\s*=\s*[\"']?([A-Za-z0-9._:-]{1,40})", re.IGNORECASE)
REDIRECTS = frozenset({301, 302, 303, 307, 308})

type Resolver = Callable[[str, int], Awaitable[list[str]]]


class FetchError(AppError):
    """The page could not be fetched. ``code`` is one of ``url_not_allowed``,
    ``fetch_failed``, ``not_html`` and ``too_large``."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class FetchedPage:
    url: str  # the final URL, after redirects
    content_type: str
    body: bytes
    charset: str | None = None  # as the server declared it, lowercase


# Python's ``is_global`` says yes to some forms that embed or alias an internal address, so IPv6
# is an allowlist (global unicast, 2000::/3) minus the ranges that tunnel to IPv4, and IPv4 has
# the one range ``is_global`` lets through.
_GLOBAL_UNICAST_V6 = ipaddress.ip_network("2000::/3")
_NOT_PUBLIC = tuple(
    ipaddress.ip_network(network)
    for network in (
        "2002::/16",
        "2001::/23",
        "2001:20::/28",
        "2001:db8::/32",
        "3fff::/20",
        "192.88.99.0/24",
    )
)


def is_public_address(value: str, *, allow_loopback: bool = False) -> bool:
    """Whether ``value`` is an address on the public internet. Loopback counts only when
    ``allow_loopback`` is set; every other internal range never does."""
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return is_public_address(str(address.ipv4_mapped), allow_loopback=allow_loopback)
        if address.is_loopback:
            return allow_loopback
        if address not in _GLOBAL_UNICAST_V6:
            return False
    if address.is_loopback:
        return allow_loopback
    if any(address in network for network in _NOT_PUBLIC if network.version == address.version):
        return False
    return address.is_global and not address.is_multicast


async def system_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _refuse(message: str) -> FetchError:
    return FetchError("url_not_allowed", message)


def _checked_parts(url: str, allowed_origins: Sequence[str]) -> tuple[str, str, int, str]:
    """``(scheme, host, port, path_and_query)`` of a URL on an allowed origin."""
    if not url or len(url) > MAX_URL_CHARS or not url.isascii() or not url.isprintable():
        raise _refuse("This address is not allowed")
    if " " in url:
        raise _refuse("This address is not allowed")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise _refuse("This address is not allowed") from None
    origin = normalize_origin(f"{parts.scheme}://{parts.netloc}")
    if origin is None or origin not in allowed_origins:
        raise _refuse("Only pages of the chatbot's allowed sites can be analyzed")
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = port if port is not None else (443 if scheme == "https" else 80)
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    return scheme, host, port, target


def normalize_page_url(url: str, allowed_origins: Sequence[str]) -> str:
    """The canonical form of a page URL (lowercase scheme and host, no default port, no
    fragment), if it is on an allowed origin. Raises ``FetchError`` (``url_not_allowed``)."""
    scheme, host, port, target = _checked_parts(url, allowed_origins)
    default_port = 443 if scheme == "https" else 80
    shown_host = f"[{host}]" if ":" in host else host
    suffix = "" if port == default_port else f":{port}"
    return f"{scheme}://{shown_host}{suffix}{target}"


async def fetch_page(
    url: str,
    allowed_origins: Sequence[str],
    *,
    allow_loopback: bool,
    timeout_seconds: float,
    max_bytes: int,
    max_redirects: int = 3,
    resolver: Resolver | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FetchedPage:
    """Download ``url`` if it is on an allowed origin. Raises ``FetchError``."""
    resolve = resolver or system_resolver
    try:
        async with asyncio.timeout(timeout_seconds):
            return await _follow(
                url, allowed_origins, allow_loopback, max_bytes, max_redirects, resolve, transport
            )
    except TimeoutError:
        raise FetchError("fetch_failed", "The page took too long to answer") from None
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError, OSError, UnicodeError):
        raise FetchError("fetch_failed", "The page could not be downloaded") from None


@asynccontextmanager
async def _connect(
    addresses: Sequence[str],
    scheme: str,
    host: str,
    port: int,
    target: str,
    headers: dict[str, str],
    transport: httpx.AsyncBaseTransport | None,
) -> AsyncIterator[httpx.Response]:
    """Stream the page from the first of the already-checked ``addresses`` that accepts a
    connection. Each attempt is pinned to that one address, with the host as SNI. Only a
    failed connection (refused, unreachable, timed out) moves on to the next address; an HTTP
    answer, or a failure after connecting, is final."""
    async with httpx.AsyncClient(
        transport=transport, follow_redirects=False, trust_env=False
    ) as client:
        for address in addresses:
            ip = f"[{address}]" if ":" in address else address
            pinned = f"{scheme}://{ip}:{port}{target}"
            async with AsyncExitStack() as stack:
                try:
                    response = await stack.enter_async_context(
                        client.stream(
                            "GET", pinned, headers=headers, extensions={"sni_hostname": host}
                        )
                    )
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    continue
                yield response
                return
    raise FetchError("fetch_failed", "The page could not be reached")


async def _follow(
    url: str,
    allowed_origins: Sequence[str],
    allow_loopback: bool,
    max_bytes: int,
    max_redirects: int,
    resolve: Resolver,
    transport: httpx.AsyncBaseTransport | None,
) -> FetchedPage:
    current = url
    for _ in range(max_redirects + 1):
        scheme, host, port, target = _checked_parts(current, allowed_origins)
        addresses = await resolve(host, port)
        if not addresses or not all(
            is_public_address(address, allow_loopback=allow_loopback) for address in addresses
        ):
            raise _refuse("This site resolves to an address that cannot be analyzed")
        host_header = host if ":" not in host else f"[{host}]"
        default_port = 443 if scheme == "https" else 80
        if port != default_port:
            host_header += f":{port}"
        headers = {
            "Host": host_header,
            "User-Agent": USER_AGENT,
            "Accept": "text/html, text/plain;q=0.9",
            "Accept-Encoding": "identity",
        }
        async with _connect(addresses, scheme, host, port, target, headers, transport) as response:
            if response.status_code in REDIRECTS:
                location = response.headers.get("location")
                if not location:
                    raise FetchError("fetch_failed", "The page redirected nowhere")
                current = urljoin(current, location)
                continue
            if response.status_code != 200:
                raise FetchError("fetch_failed", f"The page answered {response.status_code}")
            declared_type = response.headers.get("content-type", "")
            content_type = declared_type.split(";")[0].strip().lower()
            charset = _CHARSET.search(declared_type)
            if content_type not in ACCEPTED_TYPES:
                raise FetchError("not_html", "The address is not a web page")
            if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
                # We ask for no compression; a server that compresses anyway could inflate a
                # small download past the byte cap before the cap is checked.
                raise FetchError("fetch_failed", "The page answered in an unsupported encoding")
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("too_large", "The page is too large")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:  # counted here: Content-Length is only a claim
                    raise FetchError("too_large", "The page is too large")
            return FetchedPage(
                url=current,
                content_type=content_type,
                body=bytes(body),
                charset=charset.group(1).lower() if charset else None,
            )
    raise FetchError("fetch_failed", "The page redirected too many times")
