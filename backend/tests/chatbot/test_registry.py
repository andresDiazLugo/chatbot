import pytest

from app.chatbot.config import ChatbotConfig, IdentityPolicy
from app.chatbot.contract import ChannelType
from app.chatbot.registry import ManifestRegistry, ToolDenial, ToolNotAllowedError
from app.modules.contacts.contract import IdentityLevel
from tests.fakes.microapp import manifest, tool

REGISTRY = ManifestRegistry(
    [
        manifest(
            "echo",
            tool("say"),
            tool("whisper", channels=frozenset({ChannelType.WEB_WIDGET})),
            tool("secret", level=IdentityLevel.VERIFIED),
        ),
        manifest("notes", tool("add")),
    ]
)


def config(*tools: str, requirements: dict[str, IdentityLevel] | None = None) -> ChatbotConfig:
    return ChatbotConfig(
        instructions="Help.",
        enabled_tools=tools,
        identity=IdentityPolicy(tool_requirements=requirements or {}),
    )


def test_duplicate_microapp_keys_are_rejected() -> None:
    with pytest.raises(ValueError, match="echo"):
        ManifestRegistry([manifest("echo"), manifest("echo")])


def test_tools_are_found_by_full_name() -> None:
    found = REGISTRY.tool("echo.say")

    assert found is not None
    assert found.name == "say"
    assert REGISTRY.tool("echo.missing") is None


def test_unknown_tools_are_reported() -> None:
    assert REGISTRY.unknown_tools(("echo.say", "echo.nope", "billing.charge")) == [
        "billing.charge",
        "echo.nope",
    ]


def test_available_tools_are_enabled_on_the_chatbot_and_the_workspace() -> None:
    available = REGISTRY.available_tools(
        config("echo.say", "notes.add"),
        enabled_microapps=frozenset({"echo"}),
        channel=ChannelType.WHATSAPP,
        identity_level=IdentityLevel.VERIFIED,
    )

    assert [t.full_name for t in available] == ["echo.say"]


@pytest.mark.parametrize(
    ("tool_name", "chatbot_tools", "microapps", "level", "reason"),
    [
        ("billing.charge", ("echo.say",), {"echo"}, IdentityLevel.VERIFIED, ToolDenial.UNKNOWN),
        ("echo.say", ("notes.add",), {"echo"}, IdentityLevel.VERIFIED, ToolDenial.NOT_ENABLED),
        ("echo.say", ("echo.say",), {"notes"}, IdentityLevel.VERIFIED, ToolDenial.MICROAPP_OFF),
        ("echo.whisper", ("echo.whisper",), {"echo"}, IdentityLevel.VERIFIED, ToolDenial.CHANNEL),
        ("echo.secret", ("echo.secret",), {"echo"}, IdentityLevel.DECLARED, ToolDenial.IDENTITY),
    ],
)
def test_tool_calls_outside_the_rules_are_denied(
    tool_name: str,
    chatbot_tools: tuple[str, ...],
    microapps: set[str],
    level: IdentityLevel,
    reason: ToolDenial,
) -> None:
    with pytest.raises(ToolNotAllowedError) as error:
        REGISTRY.authorize(
            tool_name,
            config(*chatbot_tools),
            enabled_microapps=frozenset(microapps),
            channel=ChannelType.WHATSAPP,
            identity_level=level,
        )

    assert error.value.reason is reason


def test_chatbot_can_require_a_stronger_identity_than_the_tool() -> None:
    strict = config("echo.say", requirements={"echo.say": IdentityLevel.VERIFIED})

    with pytest.raises(ToolNotAllowedError) as error:
        REGISTRY.authorize(
            "echo.say",
            strict,
            enabled_microapps=frozenset({"echo"}),
            channel=ChannelType.WHATSAPP,
            identity_level=IdentityLevel.ANONYMOUS,
        )

    assert error.value.reason is ToolDenial.IDENTITY


def test_chatbot_cannot_lower_the_identity_a_tool_requires() -> None:
    lenient = config("echo.secret", requirements={"echo.secret": IdentityLevel.ANONYMOUS})

    with pytest.raises(ToolNotAllowedError):
        REGISTRY.authorize(
            "echo.secret",
            lenient,
            enabled_microapps=frozenset({"echo"}),
            channel=ChannelType.WHATSAPP,
            identity_level=IdentityLevel.DECLARED,
        )


def test_allowed_call_returns_the_tool() -> None:
    spec = REGISTRY.authorize(
        "echo.secret",
        config("echo.secret"),
        enabled_microapps=frozenset({"echo"}),
        channel=ChannelType.WHATSAPP,
        identity_level=IdentityLevel.VERIFIED,
    )

    assert spec.full_name == "echo.secret"
