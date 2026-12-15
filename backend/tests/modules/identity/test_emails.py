"""Email templates: short Spanish texts, token only in the URL fragment."""

from collections.abc import Callable

import pytest

from app.modules.identity import emails
from app.shared.mail import EmailMessage

LINK = "http://w/verify-email#token=mht_abc"

BUILDERS: list[Callable[[str, str], EmailMessage]] = [
    emails.verification_email,
    emails.reset_email,
    emails.already_registered_email,
]


@pytest.mark.parametrize("build", BUILDERS)
def test_links_put_the_token_in_the_fragment(build: Callable[[str, str], EmailMessage]) -> None:
    message = build("ana@mail.com", LINK)

    assert message.to == "ana@mail.com"
    assert message.subject
    assert LINK in message.text
    assert LINK in message.html
    assert "?token=" not in message.text + message.html
    assert "#token=" in message.text and "#token=" in message.html


def test_verification_email_is_in_spanish() -> None:
    message = emails.verification_email("ana@mail.com", LINK)

    assert "Verificá" in message.subject
    assert "24 horas" in message.text


def test_reset_email_says_it_expires_in_30_minutes() -> None:
    assert "30 minutos" in emails.reset_email("ana@mail.com", LINK).text


def test_already_registered_email_explains_and_offers_reset() -> None:
    message = emails.already_registered_email("ana@mail.com", LINK)

    assert "ya tiene una cuenta" in message.text


@pytest.mark.parametrize("build", BUILDERS)
def test_html_escapes_values(build: Callable[[str, str], EmailMessage]) -> None:
    message = build("a@b.com", 'http://w/x#token=a"><script>alert(1)</script>')

    assert "<script>" not in message.html
    assert "&lt;script&gt;" in message.html
