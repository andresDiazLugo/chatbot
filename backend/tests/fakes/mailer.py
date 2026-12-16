"""A mailer that records messages instead of sending them."""

import re
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.identity import contract
from app.modules.identity.contract import Register, RequestMeta
from app.shared.mail import EmailMessage, MailError

_TOKEN = re.compile(r"#token=([A-Za-z0-9_-]+)")


class FakeMailer:
    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[EmailMessage] = []
        self.fail = fail

    async def send(self, message: EmailMessage) -> None:
        if self.fail:
            raise MailError("Could not send the email (fake failure)")
        self.sent.append(message)

    def last_token(self) -> str:
        """The token in the fragment (`#token=`) of the last message's text."""
        match = _TOKEN.search(self.sent[-1].text)
        if match is None:
            raise AssertionError("The last message has no #token= link")
        return match.group(1)


async def register_and_deliver(
    session: AsyncSession,
    mailer: FakeMailer,
    data: Register,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> None:
    """Register, then send the pending email the way the router does after answering."""
    pending = await contract.register(session, data, meta, settings, now=now)
    if pending is not None:
        await contract.deliver_email(session, mailer, pending, meta)


async def forgot_and_deliver(
    session: AsyncSession,
    mailer: FakeMailer,
    email: str,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> None:
    pending = await contract.forgot_password(session, email, meta, settings, now=now)
    if pending is not None:
        await contract.deliver_email(session, mailer, pending, meta)
