"""Password rules (NIST SP 800-63B) and Argon2id hashing.

Error messages are fixed strings: they never include the password.
"""

import unicodedata
from importlib import resources

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.shared.errors import AppError

MIN_LENGTH = 12
MAX_LENGTH = 128
MIN_LOCAL_PART = 4  # shorter local parts match too many innocent passwords


class WeakPasswordError(AppError):
    code = "weak_password"


def _load_common_passwords() -> frozenset[str]:
    text = (
        resources.files("app.modules.identity")
        .joinpath("data/common_passwords.txt")
        .read_text(encoding="utf-8")
    )
    return frozenset(line.strip().lower() for line in text.splitlines() if line.strip())


COMMON_PASSWORDS = _load_common_passwords()

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("dummy password for constant-time verification")


def validate_password(password: str, email: str | None) -> str:
    """Return the NFKC-normalized password, or raise ``WeakPasswordError``."""
    normalized = unicodedata.normalize("NFKC", password)
    if len(normalized) < MIN_LENGTH:
        raise WeakPasswordError("Password must be at least 12 characters")
    if len(normalized) > MAX_LENGTH:
        raise WeakPasswordError("Password must be at most 128 characters")
    lowered = normalized.lower()
    if email:
        address = unicodedata.normalize("NFKC", email).strip().lower()
        local_part = address.split("@", 1)[0]
        if address in lowered or (len(local_part) >= MIN_LOCAL_PART and local_part in lowered):
            raise WeakPasswordError("Password must not contain your email")
    if lowered in COMMON_PASSWORDS:
        raise WeakPasswordError("Password is too common")
    return normalized


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError, UnicodeEncodeError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def verify_dummy(password: str) -> None:
    """Spend the same time as a real verification (unknown account); the result is ignored."""
    verify_password(_DUMMY_HASH, password)
