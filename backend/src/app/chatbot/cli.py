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
