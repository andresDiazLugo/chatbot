"""Health endpoints used by the hosting platform and monitoring.

- ``/health/live``: the process is running. Never touches dependencies.
- ``/health/ready``: the process can serve traffic (database reachable).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.system.schemas import LivenessResponse, ReadinessResponse
from app.shared.database import get_session

router = APIRouter(prefix="/health", tags=["system"])


@router.get("/live")
async def live() -> LivenessResponse:
    return LivenessResponse(status="ok")


@router.get("/ready", responses={503: {"model": ReadinessResponse}})
async def ready(
    response: Response, session: Annotated[AsyncSession, Depends(get_session)]
) -> ReadinessResponse:
    database: Literal["ok", "unavailable"] = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        database = "unavailable"

    if database != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status="unavailable", database=database)
    return ReadinessResponse(status="ok", database=database)
