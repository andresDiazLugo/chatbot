"""Webhook payload models.

Meta adds fields over time, so these models ignore unknown fields instead of rejecting
them (unlike our own ``Contract`` models). Only what intake needs is declared.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Payload(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class _Text(_Payload):
    body: str


class _Message(_Payload):
    sender: str = Field(alias="from")
    id: str
    type: str
    text: _Text | None = None


class _Profile(_Payload):
    name: str = ""


class _Contact(_Payload):
    wa_id: str
    profile: _Profile = _Profile()


class _Metadata(_Payload):
    phone_number_id: str


class _Value(_Payload):
    metadata: _Metadata
    contacts: list[_Contact] = []
    messages: list[_Message] = []


class _Change(_Payload):
    field: str
    value: _Value


class _Entry(_Payload):
    changes: list[_Change]


class IncomingText(_Payload):
    phone_number_id: str  # our number: identifies the channel
    sender_id: str  # the contact's WhatsApp id (their phone number)
    sender_name: str
    message_id: str
    text: str


class WebhookPayload(_Payload):
    object: Literal["whatsapp_business_account"]
    entry: list[_Entry]

    def text_messages(self) -> list[IncomingText]:
        """Inbound text messages. Status updates and other message types are skipped."""
        found: list[IncomingText] = []
        for entry in self.entry:
            for change in entry.changes:
                if change.field != "messages":
                    continue
                names = {c.wa_id: c.profile.name for c in change.value.contacts}
                found.extend(
                    IncomingText(
                        phone_number_id=change.value.metadata.phone_number_id,
                        sender_id=message.sender,
                        sender_name=names.get(message.sender, ""),
                        message_id=message.id,
                        text=message.text.body,
                    )
                    for message in change.value.messages
                    if message.type == "text" and message.text is not None
                )
        return found
