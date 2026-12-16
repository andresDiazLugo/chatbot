"""Origins as the browser sends them: ``scheme://host[:port]``, nothing more."""

import re
from urllib.parse import urlsplit

_DEFAULT_PORTS = {"http": 80, "https": 443}
# A browser sends the host in ASCII (punycode for international names): letters, digits,
# dots and hyphens, or an IPv6 literal. Anything else is not an origin, and a control
# character must never reach the database.
_HOST = re.compile(r"^(?:[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?|[0-9a-f:.]+)$")


def normalize_origin(value: str) -> str | None:
    """The canonical origin (lowercase, default port dropped), or ``None`` if ``value`` is not
    exactly an origin: a path (even ``/``), query, fragment, credentials or wildcard are refused.
    """
    if not value.isascii() or not value.isprintable() or " " in value:
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in _DEFAULT_PORTS or not parts.hostname:
        return None
    if parts.path or parts.query or parts.fragment or "@" in parts.netloc or "*" in value:
        return None
    if value.endswith(("?", "#")):
        return None
    scheme = parts.scheme.lower()
    host = parts.hostname.lower()
    if not _HOST.match(host):
        return None
    if ":" in host:
        host = f"[{host}]"
    suffix = f":{port}" if port is not None and port != _DEFAULT_PORTS[scheme] else ""
    return f"{scheme}://{host}{suffix}"
