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
