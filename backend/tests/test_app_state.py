"""The language model is available to the admin API next to the supervisor."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from app import main
from app.chatbot.supervisor import SupervisorResponder
from app.config import Settings


class FakeModel:
    async def complete(self, request: Any) -> Any:  # pragma: no cover - never called
        raise AssertionError


async def test_the_chat_model_is_exposed_when_there_is_a_supervisor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeModel()
    supervisor = SupervisorResponder(model=model, checkpointer=object(), default_model="m")  # type: ignore[arg-type]

    @asynccontextmanager
    async def fake_open(settings: Settings) -> AsyncIterator[SupervisorResponder]:
        yield supervisor

    monkeypatch.setattr(main, "open_supervisor", fake_open)
    app = main.create_app()

    async with app.router.lifespan_context(app):
        assert app.state.supervisor is supervisor
        assert app.state.chat_model is model


async def test_there_is_no_chat_model_without_a_supervisor(monkeypatch: pytest.MonkeyPatch) -> None:
    @asynccontextmanager
    async def no_key(settings: Settings) -> AsyncIterator[None]:
        yield None

    monkeypatch.setattr(main, "open_supervisor", no_key)
    app = main.create_app()

    async with app.router.lifespan_context(app):
        assert app.state.supervisor is None
        assert app.state.chat_model is None
