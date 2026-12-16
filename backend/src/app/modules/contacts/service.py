"""Contacts business logic."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.contacts.contract import (
    ContactChannel,
    ContactInfo,
    FindOrCreateContact,
    IdentityLevel,
)
from app.modules.contacts.models import Contact, ContactIdentity
from app.shared.repository import BaseRepository


class ContactRepository(BaseRepository[Contact]):
    model = Contact


class ContactIdentityRepository(BaseRepository[ContactIdentity]):
    model = ContactIdentity

    async def find(self, workspace_id: UUID, data: FindOrCreateContact) -> ContactIdentity | None:
        return await self.session.scalar(
            select(ContactIdentity).where(
                ContactIdentity.workspace_id == workspace_id,
                ContactIdentity.channel == data.channel,
                ContactIdentity.external_id == data.external_id,
            )
        )

    async def find_by_identity(
        self, workspace_id: UUID, channel: ContactChannel, external_id: str
    ) -> ContactIdentity | None:
        return await self.session.scalar(
            select(ContactIdentity).where(
                ContactIdentity.workspace_id == workspace_id,
                ContactIdentity.channel == channel,
                ContactIdentity.external_id == external_id,
            )
        )

    async def strongest_level(self, workspace_id: UUID, contact_id: UUID) -> IdentityLevel:
        levels = await self.session.scalars(
            select(ContactIdentity.identity_level).where(
                ContactIdentity.workspace_id == workspace_id,
                ContactIdentity.contact_id == contact_id,
            )
        )
        return max(levels, key=lambda level: level.rank, default=IdentityLevel.ANONYMOUS)


async def find_or_create_contact(
    session: AsyncSession, workspace_id: UUID, data: FindOrCreateContact
) -> ContactInfo:
    contacts = ContactRepository(session)
    identities = ContactIdentityRepository(session)

    identity = await identities.find(workspace_id, data)
    created = False
    if identity is None:
        try:
            async with session.begin_nested():  # a concurrent first message hits the constraint
                new_contact = await contacts.add(
                    Contact(workspace_id=workspace_id, display_name=data.display_name)
                )
                identity = await identities.add(_new_identity(workspace_id, new_contact.id, data))
            created = True
        except IntegrityError:
            identity = await identities.find(workspace_id, data)
            if identity is None:
                raise
    elif data.identity_level.rank > identity.identity_level.rank:
        identity.identity_level = data.identity_level
        identity.verification_method = data.verification_method
        identity.verified_at = _verified_at(data)
        await session.flush()

    contact = await contacts.get(workspace_id, identity.contact_id)
    if contact is None:  # the identity's foreign key makes this impossible
        raise LookupError(f"Contact {identity.contact_id} missing for its identity")
    return _to_info(contact, await identities.strongest_level(workspace_id, contact.id), created)


async def get_contact(
    session: AsyncSession, workspace_id: UUID, contact_id: UUID
) -> ContactInfo | None:
    contact = await ContactRepository(session).get(workspace_id, contact_id)
    if contact is None:
        return None
    level = await ContactIdentityRepository(session).strongest_level(workspace_id, contact_id)
    return _to_info(contact, level, created=False)


async def find_contact(
    session: AsyncSession, workspace_id: UUID, channel: ContactChannel, external_id: str
) -> ContactInfo | None:
    identity = await ContactIdentityRepository(session).find_by_identity(
        workspace_id, channel, external_id
    )
    if identity is None:
        return None
    return await get_contact(session, workspace_id, identity.contact_id)


def _new_identity(
    workspace_id: UUID, contact_id: UUID, data: FindOrCreateContact
) -> ContactIdentity:
    return ContactIdentity(
        workspace_id=workspace_id,
        contact_id=contact_id,
        channel=data.channel,
        external_id=data.external_id,
        identity_level=data.identity_level,
        verification_method=data.verification_method,
        verified_at=_verified_at(data),
    )


def _verified_at(data: FindOrCreateContact) -> datetime | None:
    return datetime.now(UTC) if data.identity_level is IdentityLevel.VERIFIED else None


def _to_info(contact: Contact, level: IdentityLevel, created: bool) -> ContactInfo:
    return ContactInfo(
        id=contact.id,
        workspace_id=contact.workspace_id,
        display_name=contact.display_name,
        identity_level=level,
        created=created,
    )
