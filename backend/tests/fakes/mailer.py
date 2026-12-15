"""A mailer that records messages instead of sending them."""

import re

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
