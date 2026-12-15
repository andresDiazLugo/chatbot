from typing import Any

import pytest
from pydantic import ValidationError

from app.chatbot.config import ChatbotConfig
from app.modules.contacts.contract import IdentityLevel


def config_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "instructions": "You are the assistant of a barber shop.",
        "enabled_tools": ["appointments.book", "appointments.cancel"],
    }
    data.update(overrides)
    return data


def test_defaults_are_applied() -> None:
    config = ChatbotConfig.model_validate_json(
        '{"instructions": "Answer questions about opening hours."}'
    )

    assert config.enabled_tools == ()
    assert config.model.name is None
    assert config.identity.allow_anonymous is True


def test_config_round_trips_through_json() -> None:
    config = ChatbotConfig.model_validate_json(
        ChatbotConfig.model_validate_json(
            '{"instructions": "x", "enabled_tools": ["appointments.book"],'
            ' "identity": {"tool_requirements": {"appointments.book": "VERIFIED"}}}'
        ).model_dump_json()
    )

    assert config.identity.tool_requirements == {"appointments.book": IdentityLevel.VERIFIED}


@pytest.mark.parametrize("tool", ["book", "Appointments.book", "appointments.", "a.b.c"])
def test_invalid_tool_name_is_rejected(tool: str) -> None:
    with pytest.raises(ValidationError):
        ChatbotConfig.model_validate(config_data(enabled_tools=(tool,)))


def test_duplicate_tools_are_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicated"):
        ChatbotConfig.model_validate(
            config_data(enabled_tools=("appointments.book", "appointments.book"))
        )


def test_requirement_for_a_tool_that_is_not_enabled_is_rejected() -> None:
    with pytest.raises(ValidationError, match="not enabled"):
        ChatbotConfig.model_validate_json(
            '{"instructions": "x", "identity":'
            ' {"tool_requirements": {"finance.record": "VERIFIED"}}}'
        )


def test_empty_instructions_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ChatbotConfig.model_validate(config_data(instructions=""))


def test_temperature_out_of_range_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ChatbotConfig.model_validate_json('{"instructions": "x", "model": {"temperature": 3}}')
