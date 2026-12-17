"""Application entry point.

Every module that exposes HTTP endpoints is registered here, explicitly, so this file
is the map of what the API contains.

Run locally: ``uv run uvicorn app.main:app --reload``
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app import models as _models  # noqa: F401  (loads every model; see app/models.py)
from app.chatbot.admin_router import install_error_handlers as install_chatbot_admin_errors
from app.chatbot.admin_router import router as chatbot_admin_router
from app.chatbot.knowledge.router import install_error_handlers as install_knowledge_errors
from app.chatbot.knowledge.router import router as knowledge_router
from app.chatbot.microapps_router import install_error_handlers as install_microapps_errors
from app.chatbot.microapps_router import router as microapps_router
from app.chatbot.supervisor import open_supervisor
from app.chatbot.whatsapp.router import router as whatsapp_router
from app.chatbot.widget.admin_router import install_error_handlers as install_admin_errors
from app.chatbot.widget.admin_router import router as widget_admin_router
from app.chatbot.widget.http import ApiCorsMiddleware
from app.chatbot.widget.http import install_error_handlers as install_widget_errors
from app.chatbot.widget.router import router as widget_router
from app.config import get_settings
from app.modules.identity.http import install_error_handlers as install_identity_errors
from app.modules.identity.router import router as identity_router
from app.modules.system.router import router as system_router
from app.modules.workspaces.router import install_error_handlers as install_workspaces_errors
from app.modules.workspaces.router import router as workspaces_router
from app.shared.http_errors import validation_error_handler
from app.shared.logging import RequestIdMiddleware, configure_logging
from app.shared.openapi import operation_id
from app.shared.request_body import add_body_schemas


def create_app() -> FastAPI:
    settings = get_settings()  # fail fast on missing or invalid configuration
    configure_logging(
        json_output=settings.environment in ("staging", "production"), level=settings.log_level
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_supervisor(settings) as supervisor:
            app.state.supervisor = supervisor  # None until OPENAI_API_KEY is set
            app.state.chat_model = supervisor.chat_model if supervisor else None
            yield

    app = FastAPI(
        title="MicroHub API",
        version="0.1.0",
        lifespan=lifespan,
        generate_unique_id_function=operation_id,
    )

    def openapi_with_bodies() -> dict[str, Any]:
        """FastAPI's document plus the bodies that the routes read by hand."""
        return add_body_schemas(FastAPI.openapi(app))

    app.openapi = openapi_with_bodies  # type: ignore[method-assign]
    app.add_middleware(RequestIdMiddleware)
    # Added last, so it is the outermost layer and also answers preflights. The widget API
    # (/widget/v1) does its own per-channel CORS.
    app.add_middleware(
        ApiCorsMiddleware,
        allow_origins=settings.web_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
        expose_headers=["X-Request-ID"],
    )
    install_identity_errors(app)
    install_widget_errors(app)
    install_admin_errors(app)
    install_knowledge_errors(app)
    install_chatbot_admin_errors(app)
    install_workspaces_errors(app)
    install_microapps_errors(app)
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    # Platform modules
    app.include_router(system_router)
    app.include_router(identity_router)

    # Chatbot core: channel webhooks
    app.include_router(whatsapp_router)
    app.include_router(widget_router)
    app.include_router(widget_admin_router)
    app.include_router(chatbot_admin_router)
    app.include_router(workspaces_router)
    app.include_router(microapps_router)
    app.include_router(knowledge_router)

    # Micro-apps
    # (none yet)

    return app


app = create_app()
