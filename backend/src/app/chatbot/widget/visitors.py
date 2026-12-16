"""Anonymous visitors: an opaque token the script keeps, never stored as it is."""

import hashlib
import re
import secrets
from uuid import UUID

TOKEN_PREFIX = "mhv_"  # noqa: S105  (a prefix, not a secret)
_TOKEN = re.compile(r"^mhv_[A-Za-z0-9_-]{32,64}$")


def new_visitor_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def is_visitor_token(value: str) -> bool:
    return _TOKEN.fullmatch(value) is not None


def visitor_external_id(channel_id: UUID, token: str) -> str:
    """What identifies the visitor in the database: a hash bound to the channel.

    The token alone is never stored, and a token from one channel is useless on another.
    """
    return hashlib.sha256(f"{channel_id}:{token}".encode()).hexdigest()
