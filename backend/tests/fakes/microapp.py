"""A fake micro-app manifest for registry and runtime tests."""

from app.chatbot.contract import ChannelType
from app.chatbot.manifests import Manifest, ToolContext, ToolSpec
from app.modules.contacts.contract import IdentityLevel
from app.shared.contracts import Contract


class EchoInput(Contract):
    text: str


class EchoOutput(Contract):
    echoed: str


async def echo(context: ToolContext, data: EchoInput) -> EchoOutput:
    return EchoOutput(echoed=data.text)


def tool(
    name: str,
    *,
    channels: frozenset[ChannelType] | None = None,
    level: IdentityLevel = IdentityLevel.ANONYMOUS,
    confirmation: bool = False,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=f"Fake tool {name}",
        input_model=EchoInput,
        output_model=EchoOutput,
        handler=echo,
        channels=channels,
        min_identity_level=level,
        requires_confirmation=confirmation,
    )


def manifest(key: str = "echo", *tools: ToolSpec) -> Manifest:
    return Manifest(
        key=key,
        name=key.title(),
        description=f"Fake micro-app {key}",
        agent_instructions="Repeat what the user says.",
        tools=tools or (tool("say"),),
    )
