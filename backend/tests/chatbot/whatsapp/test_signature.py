import hashlib
import hmac

from app.chatbot.whatsapp.signature import is_valid_signature

SECRET = "test-app-secret"  # noqa: S105  (test value)
BODY = b'{"object":"whatsapp_business_account"}'


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_valid_signature_is_accepted() -> None:
    assert is_valid_signature(BODY, sign(BODY), SECRET)


def test_signature_of_another_body_is_rejected() -> None:
    assert not is_valid_signature(BODY + b" ", sign(BODY), SECRET)


def test_signature_with_another_secret_is_rejected() -> None:
    assert not is_valid_signature(BODY, sign(BODY, "other"), SECRET)


def test_missing_or_malformed_header_is_rejected() -> None:
    assert not is_valid_signature(BODY, None, SECRET)
    assert not is_valid_signature(BODY, sign(BODY).removeprefix("sha256="), SECRET)
    assert not is_valid_signature(BODY, "sha256=not-hex", SECRET)
