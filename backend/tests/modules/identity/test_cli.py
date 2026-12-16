"""``set-password``: how an owner created from the command line gets a password."""

import argparse
import getpass
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.modules.identity import cli, contract
from app.modules.identity.contract import (
    AuthEventType,
    CreateUser,
    RequestMeta,
    SessionClient,
    UserNotFoundError,
)
from app.modules.identity.models import AuthEvent, User, UserPassword
from app.modules.identity.passwords import WeakPasswordError
from tests.fakes.mailer import FakeMailer, register_and_deliver

pytestmark = pytest.mark.integration

SETTINGS = get_settings()
EMAIL = "owner@mail.com"
PASSWORD = "violet tractor sunrise puzzle 91"
META = RequestMeta(ip_address="10.9.0.1")


@pytest.fixture(autouse=True)
def _same_session(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """The command opens its own session; give it the test's rolled-back one."""

    @asynccontextmanager
    async def _factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    monkeypatch.setattr(cli, "get_session_factory", lambda: _factory)


def _typed(monkeypatch: pytest.MonkeyPatch, *answers: str) -> list[str]:
    prompts: list[str] = []
    remaining = list(answers)

    def _getpass(prompt: str = "") -> str:
        prompts.append(prompt)
        return remaining.pop(0)

    monkeypatch.setattr(getpass, "getpass", _getpass)
    return prompts


def _args(email: str = EMAIL) -> argparse.Namespace:
    return argparse.Namespace(email=email)


async def _owner(db: AsyncSession, email: str | None = EMAIL) -> User:
    info = await contract.create_user(
        db,
        CreateUser(
            display_name="Owner", email=email, locale="es-AR", timezone="America/Argentina/Salta"
        ),
    )
    return (await db.execute(select(User).where(User.id == info.id))).scalar_one()


async def _passwords(db: AsyncSession) -> int:
    return (await db.execute(select(func.count()).select_from(UserPassword))).scalar_one()


async def test_set_password_lets_the_owner_log_in(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await _owner(db_session)
    assert owner.email_verified_at is None
    prompts = _typed(monkeypatch, PASSWORD, PASSWORD)

    message = await cli.set_password(_args(" OWNER@Mail.com "))  # normalized

    assert message == f"Password set for {EMAIL}."
    assert len(prompts) == 2  # typed twice, never taken from arguments or the environment
    await db_session.refresh(owner)
    assert owner.email_verified_at is not None  # whoever runs it has database access
    result = await contract.login(
        db_session, FakeMailer(), EMAIL, PASSWORD, SessionClient.WEB, META, SETTINGS
    )
    assert result.user.email == EMAIL


async def test_set_password_revokes_every_session_and_records_it(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailer = FakeMailer()
    await register_and_deliver(
        db_session,
        mailer,
        contract.Register(email=EMAIL, password="the first long passphrase 1", display_name="O"),
        META,
        SETTINGS,
    )
    await contract.verify_email(db_session, mailer.last_token())
    old = await contract.login(
        db_session,
        mailer,
        EMAIL,
        "the first long passphrase 1",
        SessionClient.MOBILE,
        META,
        SETTINGS,
    )
    _typed(monkeypatch, PASSWORD, PASSWORD)

    await cli.set_password(_args())

    now = datetime.now(UTC)
    assert await contract.authenticate(db_session, old.session_token, SETTINGS, now=now) is None
    events = (
        (
            await db_session.execute(
                select(AuthEvent).where(
                    AuthEvent.type == AuthEventType.PASSWORD_CHANGED,
                    AuthEvent.user_id == old.user.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert [event.data for event in events] == [{"via": "cli", "sessions_revoked": 1}]
    assert PASSWORD not in str(events[0].data)


async def test_set_password_mismatch_changes_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _owner(db_session)
    before = await _passwords(db_session)
    _typed(monkeypatch, PASSWORD, PASSWORD + "x")

    with pytest.raises(cli.PasswordMismatchError) as caught:
        await cli.set_password(_args())

    assert caught.value.message == "Passwords do not match"
    assert await _passwords(db_session) == before


async def test_set_password_weak_password_is_rejected(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _owner(db_session)
    before = await _passwords(db_session)
    _typed(monkeypatch, "short", "short")

    with pytest.raises(WeakPasswordError):
        await cli.set_password(_args())

    assert await _passwords(db_session) == before


async def test_set_password_unknown_email_is_user_not_found(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = await _passwords(db_session)
    _typed(monkeypatch, PASSWORD, PASSWORD)

    with pytest.raises(UserNotFoundError) as caught:
        await cli.set_password(_args("nobody@mail.com"))

    assert caught.value.code == "user_not_found"
    assert caught.value.message == "No user with email nobody@mail.com"
    assert await _passwords(db_session) == before


@pytest.mark.parametrize("email", ["a\x00b@mail.com", "a\udcffb@mail.com", "x" * 5000])
async def test_set_password_with_an_unusable_email_is_user_not_found(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, email: str
) -> None:
    _typed(monkeypatch, PASSWORD, PASSWORD)

    with pytest.raises(UserNotFoundError) as caught:
        await cli.set_password(_args(email))

    assert len(caught.value.message) < 200  # never echoes a huge argument


def test_the_command_is_registered_in_the_cli() -> None:
    from app.cli import build_parser

    args: Any = build_parser().parse_args(["set-password", "--email", EMAIL])

    assert args.handler is cli.set_password
    assert args.email == EMAIL
