"""HTTP response models for the system module."""

from typing import Literal

from app.shared.contracts import Contract


class LivenessResponse(Contract):
    status: Literal["ok"]


class ReadinessResponse(Contract):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]
