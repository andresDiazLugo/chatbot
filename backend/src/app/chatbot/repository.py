"""Database queries of the chatbot core. Every query is scoped to a workspace."""

from uuid import UUID

from sqlalchemy import delete, func, select

from app.chatbot.contract import ChannelStatus, ChannelType, ChatbotStatus, VersionState
from app.chatbot.models import Chatbot, ChatbotChannel, ChatbotVersion, WidgetPageRule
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

    async def list_not_archived(self, workspace_id: UUID) -> list[Chatbot]:
        """The workspace's chatbots that are not archived, newest first."""
        result = await self.session.scalars(
            select(Chatbot)
            .where(Chatbot.workspace_id == workspace_id, Chatbot.status != ChatbotStatus.ARCHIVED)
            .order_by(Chatbot.created_at.desc(), Chatbot.id)
        )
        return list(result)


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

    async def list_newest_first(self, workspace_id: UUID, chatbot_id: UUID) -> list[ChatbotVersion]:
        rows = await self.session.scalars(
            select(ChatbotVersion)
            .where(
                ChatbotVersion.workspace_id == workspace_id, ChatbotVersion.chatbot_id == chatbot_id
            )
            .order_by(ChatbotVersion.version_number.desc())
        )
        return list(rows)

    async def get_number(
        self, workspace_id: UUID, chatbot_id: UUID, version_number: int
    ) -> ChatbotVersion | None:
        return await self.session.scalar(
            select(ChatbotVersion).where(
                ChatbotVersion.workspace_id == workspace_id,
                ChatbotVersion.chatbot_id == chatbot_id,
                ChatbotVersion.version_number == version_number,
            )
        )

    async def delete_oldest_retired(self, workspace_id: UUID, chatbot_id: UUID, keep: int) -> None:
        """Delete the oldest RETIRED versions until the chatbot has at most ``keep``."""
        versions = await self.list_newest_first(workspace_id, chatbot_id)
        excess = len(versions) - keep
        retired = [v.id for v in reversed(versions) if v.state is VersionState.RETIRED]
        if excess > 0 and retired:
            await self.session.execute(
                delete(ChatbotVersion).where(
                    ChatbotVersion.workspace_id == workspace_id,
                    ChatbotVersion.id.in_(retired[:excess]),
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


class ChatbotChannelRepository(BaseRepository[ChatbotChannel]):
    model = ChatbotChannel

    async def count_active(self, workspace_id: UUID) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(ChatbotChannel)
            .where(
                ChatbotChannel.workspace_id == workspace_id,
                ChatbotChannel.status == ChannelStatus.ACTIVE,
            )
        )
        return count or 0

    async def find_by_account(
        self, channel_type: ChannelType, external_account_id: str
    ) -> ChatbotChannel | None:
        """Not scoped to a workspace on purpose: see ``contract.resolve_channel``."""
        return await self.session.scalar(
            select(ChatbotChannel).where(
                ChatbotChannel.type == channel_type,
                ChatbotChannel.external_account_id == external_account_id,
            )
        )

    async def get_web(
        self, workspace_id: UUID, channel_id: UUID, *, for_update: bool = False
    ) -> ChatbotChannel | None:
        """A web widget channel of the workspace; ``None`` for any other type or workspace."""
        statement = select(ChatbotChannel).where(
            ChatbotChannel.id == channel_id,
            ChatbotChannel.workspace_id == workspace_id,
            ChatbotChannel.type == ChannelType.WEB_WIDGET,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)


class WidgetPageRuleRepository(BaseRepository[WidgetPageRule]):
    model = WidgetPageRule

    async def list_for_channel(self, workspace_id: UUID, channel_id: UUID) -> list[WidgetPageRule]:
        result = await self.session.scalars(
            select(WidgetPageRule)
            .where(
                WidgetPageRule.workspace_id == workspace_id,
                WidgetPageRule.channel_id == channel_id,
            )
            .order_by(WidgetPageRule.position)
        )
        return list(result)

    async def delete_for_channel(self, workspace_id: UUID, channel_id: UUID) -> None:
        await self.session.execute(
            delete(WidgetPageRule).where(
                WidgetPageRule.workspace_id == workspace_id,
                WidgetPageRule.channel_id == channel_id,
            )
        )
