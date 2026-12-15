"""Management commands for chatbots (no admin HTTP API until authentication exists)."""

import argparse
from pathlib import Path
from uuid import UUID

from app.chatbot import contract
from app.chatbot.config import ChatbotConfig
from app.shared.database import get_session_factory


def register(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    create = subparsers.add_parser("create-chatbot", help="Create a chatbot with a first draft")
    create.add_argument("--workspace-id", required=True, type=UUID)
    create.add_argument("--name", required=True)
    create.add_argument("--config", required=True, type=Path, help="JSON file with the config")
    create.set_defaults(handler=create_chatbot)

    save = subparsers.add_parser("save-chatbot-draft", help="Save a new draft configuration")
    save.add_argument("--workspace-id", required=True, type=UUID)
    save.add_argument("--chatbot-id", required=True, type=UUID)
    save.add_argument("--config", required=True, type=Path, help="JSON file with the config")
    save.set_defaults(handler=save_draft)

    publish = subparsers.add_parser("publish-chatbot", help="Publish a chatbot's draft")
    publish.add_argument("--workspace-id", required=True, type=UUID)
    publish.add_argument("--chatbot-id", required=True, type=UUID)
    publish.set_defaults(handler=publish_chatbot)

    versions = subparsers.add_parser(
        "list-chatbot-versions", help="List a chatbot's kept versions, newest first"
    )
    versions.add_argument("--workspace-id", required=True, type=UUID)
    versions.add_argument("--chatbot-id", required=True, type=UUID)
    versions.set_defaults(handler=list_versions)

    restore = subparsers.add_parser(
        "restore-chatbot-version", help="Copy an old version into a new draft"
    )
    restore.add_argument("--workspace-id", required=True, type=UUID)
    restore.add_argument("--chatbot-id", required=True, type=UUID)
    restore.add_argument("--version", required=True, type=int)
    restore.set_defaults(handler=restore_version)

    chat = subparsers.add_parser("chat", help="Talk to a chatbot from the terminal")
    chat.add_argument("--workspace-id", required=True, type=UUID)
    chat.add_argument("--chatbot-id", required=True, type=UUID)
    chat.set_defaults(handler=chat_with_chatbot)

    whatsapp = subparsers.add_parser(
        "add-whatsapp-channel", help="Publish a chatbot on a WhatsApp Cloud API number"
    )
    whatsapp.add_argument("--workspace-id", required=True, type=UUID)
    whatsapp.add_argument("--chatbot-id", required=True, type=UUID)
    whatsapp.add_argument("--phone-number-id", required=True, help="From Meta's WhatsApp setup")
    whatsapp.add_argument("--display-phone-number", required=True)
    whatsapp.add_argument("--business-account-id", required=True)
    whatsapp.set_defaults(handler=add_whatsapp_channel)

    disable = subparsers.add_parser("disable-channel", help="Stop a channel from receiving")
    disable.add_argument("--workspace-id", required=True, type=UUID)
    disable.add_argument("--channel-id", required=True, type=UUID)
    disable.set_defaults(handler=disable_channel)


def _describe(chatbot: contract.ChatbotInfo) -> str:
    return (
        f"Chatbot {chatbot.name} ({chatbot.id}): {chatbot.status}, "
        f"published v{chatbot.published_version or '-'}, draft v{chatbot.draft_version or '-'}"
    )


async def create_chatbot(args: argparse.Namespace) -> str:
    data = contract.CreateChatbot(
        name=args.name, config=ChatbotConfig.model_validate_json(args.config.read_text())
    )
    async with get_session_factory()() as session:
        chatbot = await contract.create_chatbot(session, args.workspace_id, data)
        await session.commit()
    return _describe(chatbot)


async def save_draft(args: argparse.Namespace) -> str:
    config = ChatbotConfig.model_validate_json(args.config.read_text())
    async with get_session_factory()() as session:
        chatbot = await contract.save_draft(session, args.workspace_id, args.chatbot_id, config)
        await session.commit()
    return _describe(chatbot)


async def publish_chatbot(args: argparse.Namespace) -> str:
    async with get_session_factory()() as session:
        chatbot = await contract.publish_draft(session, args.workspace_id, args.chatbot_id)
        await session.commit()
    return _describe(chatbot)


async def list_versions(args: argparse.Namespace) -> str:
    async with get_session_factory()() as session:
        versions = await contract.list_versions(session, args.workspace_id, args.chatbot_id)
    lines = []
    for version in versions:
        preview = " ".join(version.config.instructions.split())
        if len(preview) > 60:
            preview = preview[:57] + "..."
        lines.append(
            f"v{version.version_number:<3} {version.state:<9} "
            f"{version.created_at:%Y-%m-%d %H:%M}  {preview}"
        )
    return "\n".join(lines)


async def restore_version(args: argparse.Namespace) -> str:
    async with get_session_factory()() as session:
        chatbot = await contract.restore_version(
            session, args.workspace_id, args.chatbot_id, args.version
        )
        await session.commit()
    return _describe(chatbot) + f" (restored from v{args.version}; publish it to use it)"


async def chat_with_chatbot(args: argparse.Namespace) -> str:
    from app.chatbot.responder import PlaceholderResponder
    from app.chatbot.router import DeterministicResponder
    from app.chatbot.supervisor import open_supervisor
    from app.chatbot.terminal import chat_loop
    from app.config import get_settings

    async with open_supervisor(get_settings()) as supervisor:
        if supervisor is None:
            print("OPENAI_API_KEY is not set: free-text messages get the placeholder reply.")
        responder = DeterministicResponder(fallback=supervisor or PlaceholderResponder())
        async with get_session_factory()() as session:
            await chat_loop(session, responder, args.workspace_id, args.chatbot_id, input, print)
    return "Bye."


def _describe_channel(channel: contract.ChannelInfo) -> str:
    return (
        f"Channel {channel.type} {channel.external_account_id} ({channel.id}): "
        f"{channel.status}, chatbot {channel.chatbot_id}"
    )


async def add_whatsapp_channel(args: argparse.Namespace) -> str:
    data = contract.AddWhatsAppChannel(
        phone_number_id=args.phone_number_id,
        display_phone_number=args.display_phone_number,
        business_account_id=args.business_account_id,
    )
    async with get_session_factory()() as session:
        channel = await contract.add_whatsapp_channel(
            session, args.workspace_id, args.chatbot_id, data
        )
        await session.commit()
    return _describe_channel(channel)


async def disable_channel(args: argparse.Namespace) -> str:
    async with get_session_factory()() as session:
        channel = await contract.disable_channel(session, args.workspace_id, args.channel_id)
        await session.commit()
    return _describe_channel(channel)
