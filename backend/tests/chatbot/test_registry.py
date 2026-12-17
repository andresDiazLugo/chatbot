import pytest

from app.chatbot.config import ChatbotConfig, IdentityPolicy
from app.chatbot.contract import ChannelType
from app.chatbot.knowledge.tool import KNOWLEDGE_MANIFEST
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


WITH_KNOWLEDGE = ManifestRegistry(
    [manifest("echo", tool("say"), tool("secret", level=IdentityLevel.VERIFIED))],
    platform=KNOWLEDGE_MANIFEST,
)
SEARCH = "knowledge.search"


def offered(registry: ManifestRegistry, *tools: str, knowledge: bool) -> list[str]:
    return [
        t.full_name
        for t in registry.available_tools(
            config(*tools),
            enabled_microapps=frozenset({"echo"}),
            channel=ChannelType.WEB_WIDGET,
            identity_level=IdentityLevel.ANONYMOUS,
            knowledge_enabled=knowledge,
        )
    ]


def test_the_search_tool_is_offered_only_when_the_chatbot_has_knowledge() -> None:
    assert offered(WITH_KNOWLEDGE, "echo.say", knowledge=True) == ["echo.say", SEARCH]
    assert offered(WITH_KNOWLEDGE, "echo.say", knowledge=False) == ["echo.say"]


def test_the_search_tool_needs_neither_enabled_tools_nor_a_microapp() -> None:
    assert offered(WITH_KNOWLEDGE, knowledge=True) == [SEARCH]
    available = WITH_KNOWLEDGE.available_tools(
        config(),
        enabled_microapps=frozenset(),
        channel=ChannelType.WHATSAPP,
        identity_level=IdentityLevel.ANONYMOUS,
        knowledge_enabled=True,
    )
    assert [t.full_name for t in available] == [SEARCH]


def test_without_the_flag_the_search_tool_is_refused_even_if_the_model_asks() -> None:
    with pytest.raises(ToolNotAllowedError) as error:
        WITH_KNOWLEDGE.authorize(
            SEARCH,
            config("echo.say"),
            enabled_microapps=frozenset({"echo"}),
            channel=ChannelType.WEB_WIDGET,
            identity_level=IdentityLevel.VERIFIED,
            knowledge_enabled=False,
        )

    assert error.value.reason is ToolDenial.NOT_ENABLED


def test_with_the_flag_the_search_tool_is_allowed_on_every_channel() -> None:
    for channel in ChannelType:
        spec = WITH_KNOWLEDGE.authorize(
            SEARCH,
            config(),
            enabled_microapps=frozenset(),
            channel=channel,
            identity_level=IdentityLevel.ANONYMOUS,
            knowledge_enabled=True,
        )
        assert spec.full_name == SEARCH


def test_naming_the_search_tool_in_enabled_tools_neither_hides_nor_duplicates_it() -> None:
    assert offered(WITH_KNOWLEDGE, SEARCH, "echo.say", knowledge=False) == ["echo.say"]
    assert offered(WITH_KNOWLEDGE, SEARCH, "echo.say", knowledge=True) == ["echo.say", SEARCH]


def test_the_search_tool_cannot_be_enabled_by_a_chatbot_configuration() -> None:
    assert WITH_KNOWLEDGE.unknown_tools((SEARCH, "echo.say")) == [SEARCH]


def test_the_search_tool_is_found_by_name_but_is_not_a_microapp() -> None:
    found = WITH_KNOWLEDGE.tool(SEARCH)

    assert found is not None
    assert found.name == "search"
    assert [m.key for m in WITH_KNOWLEDGE.manifests()] == ["echo"]
    assert WITH_KNOWLEDGE.manifest("knowledge") is None


def test_a_microapp_cannot_take_the_platform_key() -> None:
    with pytest.raises(ValueError, match="knowledge"):
        ManifestRegistry([manifest("knowledge")], platform=KNOWLEDGE_MANIFEST)


def test_the_flag_never_relaxes_the_rules_of_microapp_tools() -> None:
    cases = [
        ("echo.say", ("notes.add",), {"echo"}, IdentityLevel.VERIFIED, ToolDenial.NOT_ENABLED),
        ("echo.say", ("echo.say",), {"notes"}, IdentityLevel.VERIFIED, ToolDenial.MICROAPP_OFF),
        ("echo.secret", ("echo.secret",), {"echo"}, IdentityLevel.DECLARED, ToolDenial.IDENTITY),
        ("billing.charge", ("echo.say",), {"echo"}, IdentityLevel.VERIFIED, ToolDenial.UNKNOWN),
    ]
    for name, enabled, microapps, level, reason in cases:
        with pytest.raises(ToolNotAllowedError) as error:
            WITH_KNOWLEDGE.authorize(
                name,
                config(*enabled),
                enabled_microapps=frozenset(microapps),
                channel=ChannelType.WHATSAPP,
                identity_level=level,
                knowledge_enabled=True,
            )
        assert error.value.reason is reason, name


def test_platform_tools_obey_the_channel_and_identity_rules_of_their_spec() -> None:
    strict = ManifestRegistry(
        [],
        platform=manifest(
            "knowledge",
            tool(
                "search", channels=frozenset({ChannelType.WEB_WIDGET}), level=IdentityLevel.VERIFIED
            ),
        ),
    )

    def attempt(channel: ChannelType, level: IdentityLevel) -> ToolDenial | None:
        try:
            strict.authorize(
                SEARCH,
                config(),
                enabled_microapps=frozenset(),
                channel=channel,
                identity_level=level,
                knowledge_enabled=True,
            )
        except ToolNotAllowedError as error:
            return error.reason
        return None

    assert attempt(ChannelType.WHATSAPP, IdentityLevel.VERIFIED) is ToolDenial.CHANNEL
    assert attempt(ChannelType.WEB_WIDGET, IdentityLevel.DECLARED) is ToolDenial.IDENTITY
    assert attempt(ChannelType.WEB_WIDGET, IdentityLevel.VERIFIED) is None
