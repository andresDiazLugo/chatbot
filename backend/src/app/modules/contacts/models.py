"""Tables owned by the contacts module."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.contacts.contract import ContactChannel, IdentityLevel, VerificationMethod
from app.shared.database import WorkspaceOwnedModel, created_at_column, str_enum


class Contact(WorkspaceOwnedModel):
    __tablename__ = "contacts"

    display_name: Mapped[str]
    notes: Mapped[str | None]
    created_at: Mapped[datetime] = created_at_column()


class ContactIdentity(WorkspaceOwnedModel):
    """One way to reach a contact. The same phone can be a contact in several workspaces."""

    __tablename__ = "contact_identities"
    __table_args__ = (UniqueConstraint("workspace_id", "channel", "external_id"),)

    contact_id: Mapped[UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    channel: Mapped[ContactChannel] = mapped_column(str_enum(ContactChannel))
    external_id: Mapped[str]
    identity_level: Mapped[IdentityLevel] = mapped_column(str_enum(IdentityLevel))
    verification_method: Mapped[VerificationMethod | None] = mapped_column(
        str_enum(VerificationMethod)
    )
    verified_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at_column()
