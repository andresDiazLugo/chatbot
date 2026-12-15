"""Session and one-time tokens: random, prefixed, stored only as SHA-256 hex.

The stored hash covers the full token, including its ``mhs_``/``mht_`` prefix.
"""

import hashlib
import secrets
from typing import Literal, NamedTuple


class IssuedToken(NamedTuple):
    plain: str  # shown once, never stored or logged
    hashed: str  # SHA-256 hex of the full token (prefix included), the only form we store

    def __repr__(self) -> str:
        return f"IssuedToken(plain='***', hashed={self.hashed!r})"


def hash_token(plain: str) -> str:
    return hashlib.sha256(plain.encode()).hexdigest()


def issue_token(prefix: Literal["mhs_", "mht_"]) -> IssuedToken:
    plain = prefix + secrets.token_urlsafe(32)
    return IssuedToken(plain=plain, hashed=hash_token(plain))
