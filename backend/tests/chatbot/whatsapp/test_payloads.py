import pytest
from pydantic import ValidationError

from app.chatbot.whatsapp.payloads import WebhookPayload
from tests.chatbot.whatsapp import payloads


def test_text_message_is_extracted() -> None:
    webhook = WebhookPayload.model_validate(payloads.text_message())

    [message] = webhook.text_messages()

    assert message.phone_number_id == "111222333"
    assert message.sender_id == "5491155550000"
    assert message.sender_name == "Juan"
    assert message.message_id == "wamid.HBgN1"
    assert message.text == "Hola"


def test_status_updates_carry_no_messages() -> None:
    assert WebhookPayload.model_validate(payloads.status_update()).text_messages() == []


def test_non_text_messages_are_skipped() -> None:
    assert WebhookPayload.model_validate(payloads.image_message()).text_messages() == []


def test_malformed_payload_is_rejected() -> None:
    with pytest.raises(ValidationError):
        WebhookPayload.model_validate({"object": "whatsapp_business_account", "entry": "x"})
