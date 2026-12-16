"""HTTP helpers shared by every module."""

import ipaddress

from fastapi import Request

from app.config import Settings


def _trusted(address: str, networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


def client_ip(request: Request, settings: Settings) -> str | None:
    """The socket peer, or behind a trusted proxy the rightmost untrusted forwarded address.

    A forwarded header from any other peer is ignored: trusting it would let anyone dodge
    the IP limits.
    """
    if request.client is None:
        return None
    peer = request.client.host
    networks = []
    for entry in settings.trusted_proxy_ips:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    if not _trusted(peer, networks):
        return peer
    forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
    for part in reversed([item.strip() for item in forwarded.split(",")]):
        if not part or _trusted(part, networks):
            continue
        try:
            ipaddress.ip_address(part)
        except ValueError:
            return peer  # garbage in the header: do not trust any of it
        return part
    return peer
