"""Verification of the ``X-Hub-Signature-256`` header Meta adds to every webhook."""

import hashlib
import hmac

PREFIX = "sha256="


def is_valid_signature(body: bytes, header: str | None, app_secret: str) -> bool:
    """True if ``header`` is the HMAC-SHA256 of the raw body with the app secret."""
    if header is None or not header.startswith(PREFIX):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix(PREFIX))
