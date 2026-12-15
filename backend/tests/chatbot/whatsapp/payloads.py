"""Webhook payloads shaped like the ones the WhatsApp Cloud API sends."""

import json
from typing import Any


def text_message(
    phone_number_id: str = "111222333",
    sender: str = "5491155550000",
    message_id: str = "wamid.HBgN1",
    body: str = "Hola",
    name: str = "Juan",
) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "444555666",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "5491155559999",
                                "phone_number_id": phone_number_id,
                            },
                            "contacts": [{"profile": {"name": name}, "wa_id": sender}],
                            "messages": [
                                {
                                    "from": sender,
                                    "id": message_id,
                                    "timestamp": "1765771200",
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def status_update() -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "444555666",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "5491155559999",
                                "phone_number_id": "111222333",
                            },
                            "statuses": [
                                {"id": "wamid.out", "status": "delivered", "timestamp": "1"}
                            ],
                        },
                    }
                ],
            }
        ],
    }


def image_message() -> dict[str, Any]:
    payload = text_message()
    message = payload["entry"][0]["changes"][0]["value"]["messages"][0]
    del message["text"]
    message["type"] = "image"
    message["image"] = {"id": "media-1", "mime_type": "image/jpeg"}
    return payload


def as_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload).encode()
