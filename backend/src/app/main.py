"""Application entry point.

Every module that exposes HTTP endpoints is registered here, explicitly, so this file
is the map of what the API contains.

Run locally: ``uv run uvicorn app.main:app --reload``
"""

from fastapi import FastAPI

from app import models as _models  # noqa: F401  (loads every model; see app/models.py)
from app.chatbot.whatsapp.router import router as whatsapp_router
from app.config import get_settings
from app.modules.system.router import router as system_router


def create_app() -> FastAPI:
    get_settings()  # fail fast on missing or invalid configuration

    app = FastAPI(title="MicroHub API", version="0.1.0")

    # Platform modules
    app.include_router(system_router)

    # Chatbot core: channel webhooks
    app.include_router(whatsapp_router)

    # Micro-apps
    # (none yet)

    return app


app = create_app()
