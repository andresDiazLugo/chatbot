"""Search the approved knowledge of one chatbot.

Only active chunks are found, always scoped by workspace and chatbot. Any word of the question
may match, accents and plural forms included, and chunks matching more words rank first.
"""

import re
from uuid import UUID

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.knowledge.contract import SearchHit
from app.chatbot.knowledge.models import KnowledgeChunk, KnowledgeSource

MAX_QUERY_CHARACTERS = 200
_UNSEARCHABLE = re.compile("[\x00-\x1f\x7f]")


async def has_active_knowledge(session: AsyncSession, workspace_id: UUID, chatbot_id: UUID) -> bool:
    found = await session.scalar(
        select(KnowledgeSource.id)
        .where(
            KnowledgeSource.workspace_id == workspace_id,
            KnowledgeSource.chatbot_id == chatbot_id,
            KnowledgeSource.active_revision.is_not(None),
        )
        .limit(1)
    )
    return found is not None


async def search(
    session: AsyncSession, workspace_id: UUID, chatbot_id: UUID, query: str, limit: int = 4
) -> list[SearchHit]:
    """The best-matching *approved* chunks of this chatbot. Any word of the question may
    match (accents and plural forms included); chunks matching more words rank first."""
    cleaned = " ".join(_UNSEARCHABLE.sub(" ", query).split())[:MAX_QUERY_CHARACTERS]
    if not cleaned:
        return []
    strict = func.websearch_to_tsquery(
        cast(KnowledgeSource.language, REGCONFIG), func.unaccent(cleaned)
    )
    loose = cast(func.replace(cast(strict, Text), " & ", " | "), TSQUERY)
    rows = await session.execute(
        select(KnowledgeSource.url, KnowledgeChunk.heading, KnowledgeChunk.text)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .where(
            KnowledgeSource.workspace_id == workspace_id,
            KnowledgeSource.chatbot_id == chatbot_id,
            KnowledgeChunk.workspace_id == workspace_id,
            KnowledgeChunk.revision == KnowledgeSource.active_revision,
            KnowledgeChunk.search_vector.op("@@")(loose),
        )
        .order_by(func.ts_rank_cd(KnowledgeChunk.search_vector, loose).desc(), KnowledgeChunk.id)
        .limit(max(1, min(limit, 10)))
    )
    return [
        SearchHit(source_url=url, heading=heading, text=text) for url, heading, text in rows.all()
    ]
