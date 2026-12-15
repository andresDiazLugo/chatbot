"""SmtpMailer with smtplib faked: nothing touches the network."""

import logging
import smtplib
from types import TracebackType
from typing import Any, ClassVar

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.shared import mail
from app.shared.mail import EmailMessage, MailError, SmtpMailer
from tests.fakes.mailer import FakeMailer

TOKEN = "mht_SECRET-TOKEN-123"
PASSWORD = "smtp-pass-456"
BODY = f"open http://w/reset-password#token={TOKEN}"


class FakeSMTP:
    instances: ClassVar[list["FakeSMTP"]] = []
    fail_on: ClassVar[str | None] = None

    def __init__(self, host: str, port: int, timeout: float | None = None) -> None:
        self.host, self.port = host, port
        self.calls: list[str] = []
        self.login_args: tuple[str, str] | None = None
        self.sendmail_args: tuple[str, list[str], Any] | None = None
        FakeSMTP.instances.append(self)

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    def starttls(self, **kwargs: Any) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append("login")
        self.login_args = (user, password)

    def sendmail(self, from_addr: str, to_addrs: list[str], msg: Any) -> None:
        self.calls.append("sendmail")
        if FakeSMTP.fail_on == "sendmail":
            raise OSError(f"connection lost while sending {BODY} with {PASSWORD}")
        self.sendmail_args = (from_addr, to_addrs, msg)


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSMTP.instances = []
    FakeSMTP.fail_on = None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


def settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@localhost:5433/db",  # type: ignore[arg-type]
        **overrides,
    )


def message() -> EmailMessage:
    return EmailMessage(to="ana@mail.com", subject="Hola", text=BODY, html=f"<p>{BODY}</p>")


async def test_smtp_mailer_sends_through_smtplib() -> None:
    await SmtpMailer(settings(smtp_host="smtp.test", smtp_port=2525)).send(message())

    (smtp,) = FakeSMTP.instances
    assert (smtp.host, smtp.port) == ("smtp.test", 2525)
    assert smtp.sendmail_args is not None
    from_addr, to_addrs, raw = smtp.sendmail_args
    assert from_addr == "no-reply@microhub.local"
    assert to_addrs == ["ana@mail.com"]
    text = raw.decode() if isinstance(raw, bytes) else raw
    assert "Subject: Hola" in text
    assert "From: MicroHub <no-reply@microhub.local>" in text
    assert "To: ana@mail.com" in text
    assert "text/plain" in text
    assert "text/html" in text


async def test_starttls_only_when_configured() -> None:
    await SmtpMailer(settings()).send(message())
    await SmtpMailer(settings(smtp_starttls=True)).send(message())

    plain, secure = FakeSMTP.instances
    assert "starttls" not in plain.calls
    assert secure.calls[:1] == ["starttls"]


async def test_login_only_when_a_username_is_set_using_the_secret_value() -> None:
    await SmtpMailer(settings()).send(message())
    await SmtpMailer(
        settings(smtp_username="bot", smtp_password=SecretStr(PASSWORD), smtp_starttls=True)
    ).send(message())

    anonymous, logged = FakeSMTP.instances
    assert "login" not in anonymous.calls
    assert logged.login_args == ("bot", PASSWORD)
    assert logged.calls == ["starttls", "login", "sendmail"]  # TLS before credentials


async def test_smtp_mailer_wraps_errors_in_mail_error(caplog: pytest.LogCaptureFixture) -> None:
    FakeSMTP.fail_on = "sendmail"
    mailer = SmtpMailer(settings(smtp_username="bot", smtp_password=SecretStr(PASSWORD)))

    with caplog.at_level(logging.DEBUG), pytest.raises(MailError) as raised:
        await mailer.send(message())

    assert raised.value.code == "mail_failed"
    shown = str(raised.value) + caplog.text
    for secret in (TOKEN, PASSWORD, "open http://w"):
        assert secret not in shown
    assert raised.value.__cause__ is None
    assert not raised.value.__suppress_context__ or raised.value.__cause__ is None


async def test_header_injection_is_a_mail_error_not_a_send() -> None:
    bad = EmailMessage(to="a@b.com\nBcc: x@y.com", subject="s", text="t", html="h")

    with pytest.raises(MailError):
        await SmtpMailer(settings()).send(bad)

    assert all(smtp.sendmail_args is None for smtp in FakeSMTP.instances)


def test_smtp_password_is_a_secret_and_defaults_match_mailpit() -> None:
    config = settings(smtp_password=SecretStr(PASSWORD))

    assert PASSWORD not in repr(config)
    assert (config.smtp_host, config.smtp_port) == ("localhost", 1025)
    assert config.smtp_username is None
    assert config.smtp_starttls is False
    assert config.smtp_from == "MicroHub <no-reply@microhub.local>"
    assert str(config.public_web_url) == "http://localhost:5173/"
    assert config.web_origins == ["http://localhost:5173"]
    assert config.trusted_proxy_ips == []


def test_get_mailer_returns_an_smtp_mailer() -> None:
    assert isinstance(mail.get_mailer(), SmtpMailer)


async def test_fake_mailer_extracts_the_last_token() -> None:
    fake = FakeMailer()
    await fake.send(message())
    await fake.send(
        EmailMessage(to="a@b.com", subject="s", text="x http://w/r#token=mht_abc-_9 y", html="")
    )

    assert fake.last_token() == "mht_abc-_9"


async def test_fake_mailer_can_fail() -> None:
    with pytest.raises(MailError):
        await FakeMailer(fail=True).send(message())


async def test_mail_error_keeps_no_reference_to_the_original_error() -> None:
    # The original SMTP error can echo the token or the password in its text.
    FakeSMTP.fail_on = "sendmail"
    mailer = SmtpMailer(settings(smtp_username="bot", smtp_password=SecretStr(PASSWORD)))

    with pytest.raises(MailError) as raised:
        await mailer.send(message())

    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
