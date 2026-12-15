"""The boundary between the conversation engine and the channels that deliver replies.

The engine depends on ``MessageSender`` only, never on a provider's API.
"""

from typing import Protocol

from app.shared.errors import AppError


class MessageSendError(AppError):
    code = "message_send_failed"


class MessageSender(Protocol):
    async def send_text(self, account_id: str, to: str, text: str) -> str:
        """Send ``text`` from our ``account_id`` to ``to``; return the provider message id.

        Raises ``MessageSendError``.
        """
        ...
