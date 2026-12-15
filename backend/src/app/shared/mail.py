"""Sending email: a `Mailer` protocol, an SMTP implementation and a FastAPI dependency.

`smtplib` is blocking, so `SmtpMailer` runs it in a thread. Errors become `MailError`
with a generic message: the message body (which may carry a one-time token) and the SMTP
password are never put in an exception or a log line.
"""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage as MimeMessage
from email.utils import parseaddr
from typing import Protocol

from app.config import Settings, get_settings
from app.shared.contracts import Contract
from app.shared.errors import AppError

logger = logging.getLogger(__name__)

SMTP_TIMEOUT_SECONDS = 10.0


class EmailMessage(Contract):
    to: str
    subject: str
    text: str
    html: str


class MailError(AppError):
    code = "mail_failed"


class Mailer(Protocol):
    async def send(self, message: EmailMessage) -> None:
        """Deliver ``message``. Raises `MailError` when it cannot."""
        ...


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send(self, message: EmailMessage) -> None:
        failure: str | None = None
        try:
            await asyncio.to_thread(self._send, message)
        except (OSError, smtplib.SMTPException, ValueError) as error:
            # Only the error type is kept: its text could echo the token or the password.
            failure = type(error).__name__
        if failure is not None:
            # Raised outside the except block so the original error is not kept
            # in `__context__`.
            logger.warning("SMTP delivery failed", extra={"error_type": failure})
            raise MailError(f"Could not send the email ({failure})")

    def _send(self, message: EmailMessage) -> None:
        settings = self._settings
        mime = MimeMessage()
        mime["From"] = settings.smtp_from
        mime["To"] = message.to
        mime["Subject"] = message.subject
        mime.set_content(message.text)
        mime.add_alternative(message.html, subtype="html")
        sender = parseaddr(settings.smtp_from)[1]
        with smtplib.SMTP(
            settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS
        ) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                password = (
                    settings.smtp_password.get_secret_value() if settings.smtp_password else ""
                )
                smtp.login(settings.smtp_username, password)
            smtp.sendmail(sender, [message.to], mime.as_bytes())


def get_mailer() -> Mailer:
    return SmtpMailer(get_settings())
