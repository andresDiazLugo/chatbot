from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.contract import CreateUser, SessionClient, create_user
from app.modules.identity.models import AuthSession, User, UserPassword

pytestmark = pytest.mark.integration


def _new_user(email: str) -> CreateUser:
    return CreateUser(display_name="Ana", email=email, locale="es-AR", timezone="UTC")


async def test_create_user_stores_normalized_email(db_session: AsyncSession) -> None:
    info = await create_user(db_session, _new_user(" Ana@Mail.COM "))

    assert info.email == "ana@mail.com"
    stored = await db_session.get(User, info.id)
    assert stored is not None
    assert stored.email == "ana@mail.com"
    assert stored.email_verified_at is None


async def test_password_row_is_deleted_with_its_user(db_session: AsyncSession) -> None:
    info = await create_user(db_session, _new_user("ana@mail.com"))
    db_session.add(UserPassword(user_id=info.id, password_hash="hash"))
    await db_session.flush()

    user = await db_session.get(User, info.id)
    assert user is not None
    await db_session.delete(user)
    await db_session.flush()

    rows = (
        await db_session.execute(select(UserPassword).where(UserPassword.user_id == info.id))
    ).all()
    assert rows == []


async def test_session_token_hash_is_unique(db_session: AsyncSession) -> None:
    info = await create_user(db_session, _new_user("ana@mail.com"))
    now = datetime.now(UTC)

    def make() -> AuthSession:
        return AuthSession(
            user_id=info.id,
            token_hash="same-hash",
            client=SessionClient.WEB,
            last_seen_at=now,
            expires_at=now + timedelta(days=60),
        )

    db_session.add(make())
    await db_session.flush()
    db_session.add(make())
    with pytest.raises(IntegrityError):
        await db_session.flush()
