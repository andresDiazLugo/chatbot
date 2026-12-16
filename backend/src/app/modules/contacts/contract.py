"""Public contract of the contacts module.

A contact is someone a workspace deals with (a barber's client, a candidate). Contacts
are reachable through identities: a WhatsApp number, a web visitor id, a tenant user id.
The functions delegate to ``service``; it is imported inside each function because
``service`` itself uses the types defined here.
"""

from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.contracts import Contract


class IdentityLevel(StrEnum):
    """How sure we are of who a contact is (ADR-0008, section 4). Ordered weakest first."""

    ANONYMOUS = "ANONYMOUS"
    DECLARED = "DECLARED"
    VERIFIED = "VERIFIED"

    @property
    def rank(self) -> int:
        return list(IdentityLevel).index(self)


class VerificationMethod(StrEnum):
    CHANNEL = "CHANNEL"  # the channel itself vouches, e.g. WhatsApp delivers the phone number
    TENANT_TOKEN = "TENANT_TOKEN"  # noqa: S105  (a method name, not a secret)
    OTP = "OTP"


class ContactChannel(StrEnum):
    WHATSAPP = "WHATSAPP"
    WEB_WIDGET = "WEB_WIDGET"
    API = "API"


class FindOrCreateContact(Contract):
    channel: ContactChannel
    external_id: str = Field(min_length=1, max_length=200)
    identity_level: IdentityLevel
    verification_method: VerificationMethod | None = None
    display_name: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def verified_needs_a_method(self) -> Self:
        if self.identity_level is IdentityLevel.VERIFIED and self.verification_method is None:
            raise ValueError("A VERIFIED identity needs a verification_method")
        return self


class ContactInfo(Contract):
    id: UUID
    workspace_id: UUID
    display_name: str
    identity_level: IdentityLevel
    created: bool = False


async def find_or_create_contact(
    session: AsyncSession, workspace_id: UUID, data: FindOrCreateContact
) -> ContactInfo:
    """Return the contact behind this identity in the workspace, creating it if new.

    A stronger identity level raises the stored one; a weaker one never lowers it.
    """
    from app.modules.contacts import service

    return await service.find_or_create_contact(session, workspace_id, data)


async def get_contact(
    session: AsyncSession, workspace_id: UUID, contact_id: UUID
) -> ContactInfo | None:
    from app.modules.contacts import service

    return await service.get_contact(session, workspace_id, contact_id)


async def find_contact(
    session: AsyncSession, workspace_id: UUID, channel: ContactChannel, external_id: str
) -> ContactInfo | None:
    """The contact behind an identity, or ``None``. Never creates one."""
    from app.modules.contacts import service

    return await service.find_contact(session, workspace_id, channel, external_id)
