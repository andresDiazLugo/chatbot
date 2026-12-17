"""The streamed analysis events match the schema that is published to the frontends."""

import json

import pytest
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot.knowledge.contract import AnalysisMessage
from app.chatbot.knowledge.fetcher import FetchError
from tests.chatbot.knowledge import test_service as service
from tests.fakes.knowledge import PAGE, Fetch, Model, chunks_json

pytestmark = pytest.mark.integration

MESSAGE = TypeAdapter(AnalysisMessage)


async def test_every_event_the_analysis_can_emit_matches_its_schema(
    db_session: AsyncSession,
) -> None:
    seen: set[str] = set()
    ok = await service.world(db_session, "kn-events-ok")
    success = await service.analyze(
        db_session,
        ok,
        service.deps(
            Fetch(PAGE),
            Model(
                chunks_json(("Hours", "Open Monday to Friday.")),
                chunks_json(("Prices", "A repair costs 20 euros.")),
            ),
        ),
    )
    failing = await service.world(db_session, "kn-events-fail")
    failure = await service.analyze(
        db_session, failing, service.deps(Fetch(error=FetchError("fetch_failed", "no")))
    )

    for event in [*success, *failure]:
        parsed = MESSAGE.validate_json(json.dumps({"name": event.name, "data": event.data}))
        seen.add(parsed.name)

    assert seen == {
        *("started", "fetching", "fetched", "reading", "section", "chunk", "done", "error")
    }
