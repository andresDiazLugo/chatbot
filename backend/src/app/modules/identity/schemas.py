"""Request and response bodies of the ``/auth`` endpoints."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from app.modules.identity.contract import (
    UserInfo,
    is_storable_text,
    is_valid_email,
    normalize_email,
)

# Bounds on what the server will read at all; the real rules live in the flows.
_EMAIL_MAX = 320
_PASSWORD_MAX = 1000
_TOKEN_MAX = 300


def _no_nul(value: str) -> str:
    """Postgres text cannot hold a NUL byte or a lone surrogate: reject them before the driver."""
    if not is_storable_text(value):
        raise ValueError("Must not contain a NUL character or invalid UTF-8")
    return value


# For fields that are stored or looked up. Passwords and tokens are only hashed.
Text = Annotated[str, AfterValidator(_no_nul)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(_Body):
    email: Text = Field(max_length=_EMAIL_MAX)
    password: str = Field(max_length=_PASSWORD_MAX, repr=False)
    display_name: Text = Field(min_length=1, max_length=100)
    locale: Text = Field("es-AR", max_length=35)
    timezone: Text = Field("America/Argentina/Buenos_Aires", max_length=64)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        if not is_valid_email(normalize_email(value)):
            raise ValueError("Not a valid email address")
        return value


class VerifyEmailRequest(_Body):
    token: str = Field(max_length=_TOKEN_MAX, repr=False)


class LoginRequest(_Body):
    email: Text = Field(max_length=_EMAIL_MAX)
    password: str = Field(max_length=_PASSWORD_MAX, repr=False)
    client: Literal["web", "mobile"]


class ForgotPasswordRequest(_Body):
    email: Text = Field(max_length=_EMAIL_MAX)


class ResetPasswordRequest(_Body):
    token: str = Field(max_length=_TOKEN_MAX, repr=False)
    new_password: str = Field(max_length=_PASSWORD_MAX, repr=False)


class ChangePasswordRequest(_Body):
    current_password: str = Field(max_length=_PASSWORD_MAX, repr=False)
    new_password: str = Field(max_length=_PASSWORD_MAX, repr=False)


class StatusResponse(BaseModel):
    status: Literal["check_your_email"] = "check_your_email"


class LoginResponse(BaseModel):
    """``token`` and ``expires_at`` are present only for ``client: "mobile"``."""

    user: UserInfo
    token: str | None = Field(None, repr=False)
    expires_at: datetime | None = None


class RevokedResponse(BaseModel):
    revoked: int
