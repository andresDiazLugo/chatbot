"""Database queries of the chatbot core. Every query is scoped to a workspace."""

from uuid import UUID

from sqlalchemy import func, select

from app.chatbot.contract import ChatbotStatus, VersionState
from app.chatbot.models import Chatbot, ChatbotVersion
from app.shared.repository import BaseRepository


class ChatbotRepository(BaseRepository[Chatbot]):
    model = Chatbot

    async def get_for_update(self, workspace_id: UUID, chatbot_id: UUID) -> Chatbot | None:
        """Load the chatbot and lock its row until the transaction ends."""
        return await self.session.scalar(
            select(Chatbot)
            .where(Chatbot.id == chatbot_id, Chatbot.workspace_id == workspace_id)
            .with_for_update()
        )

    async def count_not_archived(self, workspace_id: UUID) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(Chatbot)
            .where(Chatbot.workspace_id == workspace_id, Chatbot.status != ChatbotStatus.ARCHIVED)
        )
        return count or 0


class ChatbotVersionRepository(BaseRepository[ChatbotVersion]):
    model = ChatbotVersion

    async def get_in_state(
        self, workspace_id: UUID, chatbot_id: UUID, state: VersionState
    ) -> ChatbotVersion | None:
        return await self.session.scalar(
            select(ChatbotVersion).where(
                ChatbotVersion.workspace_id == workspace_id,
                ChatbotVersion.chatbot_id == chatbot_id,
                ChatbotVersion.state == state,
            )
        )

    async def next_version_number(self, workspace_id: UUID, chatbot_id: UUID) -> int:
        latest = await self.session.scalar(
            select(func.max(ChatbotVersion.version_number)).where(
                ChatbotVersion.workspace_id == workspace_id,
                ChatbotVersion.chatbot_id == chatbot_id,
            )
        )
        return (latest or 0) + 1
