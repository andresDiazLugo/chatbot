"""Application entry point.

Every module that exposes HTTP endpoints is registered here, explicitly, so this file
is the map of what the API contains.

Run locally: ``uv run uvicorn app.main:app --reload``
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import models as _models  # noqa: F401  (loads every model; see app/models.py)
from app.chatbot.supervisor import open_supervisor
from app.chatbot.whatsapp.router import router as whatsapp_router
from app.config import get_settings
from app.modules.system.router import router as system_router
from app.shared.logging import RequestIdMiddleware, configure_logging


def create_app() -> FastAPI:
    settings = get_settings()  # fail fast on missing or invalid configuration
    configure_logging(
        json_output=settings.environment in ("staging", "production"), level=settings.log_level
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_supervisor(settings) as supervisor:
            app.state.supervisor = supervisor  # None until OPENAI_API_KEY is set
            yield

    app = FastAPI(title="MicroHub API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(RequestIdMiddleware)

    # Platform modules
    app.include_router(system_router)

    # Chatbot core: channel webhooks
    app.include_router(whatsapp_router)

    # Micro-apps
    # (none yet)

    return app


app = create_app()
