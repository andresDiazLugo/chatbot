"""Password reset and change: forgot_password, reset_password, change_password."""

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.modules.identity import auth, contract
from app.modules.identity.contract import (
    AuthenticatedUser,
    AuthEventType,
    InvalidCredentialsError,
    InvalidOrExpiredTokenError,
    LoginResult,
    OneTimeTokenPurpose,
    Register,
    RequestMeta,
    SessionClient,
    TooManyAttemptsError,
    UserStatus,
)
from app.modules.identity.models import (
    AuthEvent,
    AuthOneTimeToken,
    AuthSession,
    AuthThrottle,
    User,
    UserPassword,
)
from app.modules.identity.passwords import WeakPasswordError
from app.modules.identity.throttle import throttle_key
from app.modules.identity.tokens import hash_token
from tests.fakes.mailer import FakeMailer, forgot_and_deliver, register_and_deliver

pytestmark = pytest.mark.integration

T0 = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)
PASSWORD = "Tr1cky-Lantern-Quokka"
NEW_PASSWORD = "Brand-New-Walrus-Pass9"
WRONG = "Wrong-Passw0rd-Giraffe"
EMAIL = "ana@mail.com"
META = RequestMeta(ip_address="10.0.0.1", user_agent="pytest")
SETTINGS = get_settings()
RESET_SUBJECT = "Restablecé tu contraseña"


def _meta(ip: str | None) -> RequestMeta:
    return RequestMeta(ip_address=ip, user_agent="pytest")


async def _register(
    db: AsyncSession,
    mailer: FakeMailer,
    email: str = EMAIL,
    meta: RequestMeta = META,
    now: datetime = T0,
) -> None:
    data = Register(email=email, password=PASSWORD, display_name="Ana")
    await register_and_deliver(db, mailer, data, meta, SETTINGS, now=now)


async def _verified(
    db: AsyncSession, mailer: FakeMailer, email: str = EMAIL, meta: RequestMeta = META
) -> None:
    await _register(db, mailer, email, meta)
    await contract.verify_email(db, mailer.last_token(), now=T0)


async def _login(
    db: AsyncSession,
    mailer: FakeMailer,
    email: str = EMAIL,
    password: str = PASSWORD,
    meta: RequestMeta = META,
    now: datetime = T0,
) -> LoginResult:
    return await contract.login(
        db, mailer, email, password, SessionClient.WEB, meta, SETTINGS, now=now
    )


async def _forgot(
    db: AsyncSession,
    mailer: FakeMailer,
    email: str = EMAIL,
    meta: RequestMeta = META,
    now: datetime = T0,
) -> None:
    await forgot_and_deliver(db, mailer, email, meta, SETTINGS, now=now)


async def _reset(
    db: AsyncSession, token: str, password: str = NEW_PASSWORD, now: datetime = T0
) -> None:
    await contract.reset_password(db, token, password, META, now=now)


def _auth(result: LoginResult) -> AuthenticatedUser:
    return AuthenticatedUser(user_id=result.user.id, session_id=result.session_id)


async def _user(db: AsyncSession, email: str = EMAIL) -> User:
    result = await db.execute(
        select(User).where(User.email == email).execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def _hash(db: AsyncSession, user_id: UUID) -> str:
    return (
        await db.execute(
            select(UserPassword.password_hash)
            .where(UserPassword.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _session_row(db: AsyncSession, session_id: UUID) -> AuthSession:
    return (
        await db.execute(
            select(AuthSession)
            .where(AuthSession.id == session_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _events(db: AsyncSession, type_: AuthEventType, user_id: UUID) -> list[AuthEvent]:
    result = await db.execute(
        select(AuthEvent)
        .where(AuthEvent.type == type_, AuthEvent.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars())


async def _token_row(db: AsyncSession, plain: str) -> AuthOneTimeToken:
    return (
        await db.execute(
            select(AuthOneTimeToken)
            .where(AuthOneTimeToken.token_hash == hash_token(plain))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _failures(db: AsyncSession, key: str) -> int | None:
    return (
        await db.execute(select(AuthThrottle.failures).where(AuthThrottle.key == key))
    ).scalar_one_or_none()


def _reset_mails(mailer: FakeMailer) -> list[str]:
    return [m.to for m in mailer.sent if m.subject == RESET_SUBJECT]


# ----------------------------------------------------------------------- forgot


async def test_forgot_unknown_email_sends_nothing_and_raises_nothing(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()

    await _forgot(db_session, mailer, "nobody@mail.com")

    assert mailer.sent == []
    assert await _failures(db_session, throttle_key("forgot-account", "nobody@mail.com")) == 1


async def test_forgot_sends_a_reset_email_with_a_30_minute_token(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)

    await _forgot(db_session, mailer, " ANA@mail.com ")  # normalized

    assert _reset_mails(mailer) == [EMAIL]
    row = await _token_row(db_session, mailer.last_token())
    assert row.purpose == OneTimeTokenPurpose.RESET_PASSWORD
    assert row.expires_at == T0 + timedelta(minutes=30)
    assert row.used_at is None
    user = await _user(db_session)
    assert len(await _events(db_session, AuthEventType.PASSWORD_RESET_REQUESTED, user.id)) == 1
    assert "/reset-password#token=" in mailer.sent[-1].text


async def test_forgot_and_register_return_the_email_instead_of_sending_it(
    db_session: AsyncSession,
) -> None:
    # No mailer is involved: the caller sends after answering, so the time to answer cannot
    # depend on the mail server (known and unknown emails take the same path to the response).
    data = Register(email=EMAIL, password=PASSWORD, display_name="Ana")
    registered = await contract.register(db_session, data, META, SETTINGS, now=T0)
    assert registered is not None
    assert registered.kind == "verify_email"
    assert registered.message.to == EMAIL
    assert "mht_" not in repr(registered)  # the repr never shows the token

    unknown = await contract.forgot_password(db_session, "nobody@mail.com", META, SETTINGS, now=T0)
    assert unknown is None

    mailer = FakeMailer()
    await contract.deliver_email(db_session, mailer, registered, META)
    await contract.verify_email(db_session, mailer.last_token(), now=T0)
    pending = await contract.forgot_password(db_session, EMAIL, META, SETTINGS, now=T0)
    assert pending is not None
    assert pending.kind == "reset_password"
    assert pending.message.subject == RESET_SUBJECT
    assert mailer.sent == [registered.message]  # forgot_password sent nothing itself


async def test_deliver_email_failure_is_recorded_and_never_raised(
    db_session: AsyncSession,
) -> None:
    data = Register(email=EMAIL, password=PASSWORD, display_name="Ana")
    pending = await contract.register(db_session, data, META, SETTINGS, now=T0)
    assert pending is not None

    await contract.deliver_email(db_session, FakeMailer(fail=True), pending, META)

    user = await _user(db_session)
    assert len(await _events(db_session, AuthEventType.EMAIL_SEND_FAILED, user.id)) == 1


async def test_forgot_over_account_limit_sends_no_fourth_email_in_an_hour(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    for n in range(3):  # a different IP each time: only the account limit applies
        await _forgot(db_session, mailer, meta=_meta(f"10.2.0.{n}"))
    assert len(_reset_mails(mailer)) == 3

    await _forgot(db_session, mailer, meta=_meta("10.2.0.9"))  # silent

    assert len(_reset_mails(mailer)) == 3
    key = throttle_key("forgot-account", EMAIL)
    assert await _failures(db_session, key) == 3  # blocked is checked before recording

    await _forgot(
        db_session, mailer, meta=_meta("10.2.0.9"), now=T0 + timedelta(hours=1, seconds=1)
    )
    assert len(_reset_mails(mailer)) == 4


async def test_forgot_over_ip_limit_is_silent_and_counts_exactly_ten(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    emails = [f"user{i}@mail.com" for i in range(11)]
    for i, email in enumerate(emails):
        await _verified(db_session, mailer, email, _meta(f"10.3.0.{i}"))
    sent_before = len(mailer.sent)
    shared = _meta("10.3.9.9")

    for email in emails[:10]:
        await _forgot(db_session, mailer, email, shared)
    assert len(mailer.sent) - sent_before == 10

    await _forgot(db_session, mailer, emails[10], shared)  # the 11th: silent

    assert len(mailer.sent) - sent_before == 10
    assert await _failures(db_session, throttle_key("forgot-ip", "10.3.9.9")) == 10
    assert await _failures(db_session, throttle_key("forgot-account", emails[10])) is None
    await _forgot(db_session, mailer, emails[10], shared, now=T0 + timedelta(hours=1, seconds=1))
    assert len(mailer.sent) - sent_before == 11


async def test_forgot_for_unverified_user_still_sends_a_reset_email(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)  # never verified

    await _forgot(db_session, mailer)

    assert _reset_mails(mailer) == [EMAIL]


async def test_forgot_for_suspended_user_sends_nothing(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    await db_session.execute(
        update(User).where(User.email == EMAIL).values(status=UserStatus.SUSPENDED)
    )
    sent_before = len(mailer.sent)

    await _forgot(db_session, mailer)

    assert len(mailer.sent) == sent_before
    unused = (
        await db_session.execute(
            select(func.count())
            .select_from(AuthOneTimeToken)
            .where(
                AuthOneTimeToken.purpose == OneTimeTokenPurpose.RESET_PASSWORD,
                AuthOneTimeToken.user_id == (await _user(db_session)).id,
            )
        )
    ).scalar_one()
    assert unused == 0


async def test_forgot_mail_failure_is_silent_and_recorded_without_the_token(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth.logger, "disabled", False)  # Alembic's fileConfig may disable it
    caplog.set_level(logging.DEBUG)
    good = FakeMailer()
    await _verified(db_session, good)
    broken = FakeMailer(fail=True)

    await _forgot(db_session, broken)  # does not raise

    user = await _user(db_session)
    failures = await _events(db_session, AuthEventType.EMAIL_SEND_FAILED, user.id)
    assert len(failures) == 1
    row = (
        await db_session.execute(
            select(AuthOneTimeToken).where(
                AuthOneTimeToken.user_id == user.id,
                AuthOneTimeToken.purpose == OneTimeTokenPurpose.RESET_PASSWORD,
            )
        )
    ).scalar_one()
    assert row.used_at is None  # issued, the user can ask again
    assert "mht_" not in json.dumps(failures[0].data)
    assert "mht_" not in caplog.text
    assert broken.sent == []


# ------------------------------------------------------------------------ reset


async def test_reset_sets_password_revokes_all_sessions_and_verifies_email(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)  # unverified: receiving the email proves ownership
    await contract.verify_email(db_session, mailer.last_token(), now=T0)
    first = await _login(db_session, mailer)
    second = await _login(db_session, mailer)
    user_id = first.user.id
    old_hash = await _hash(db_session, user_id)
    await db_session.execute(
        update(User).where(User.id == user_id).values(email_verified_at=None)
    )  # as if it was never verified
    await _forgot(db_session, mailer)

    await _reset(db_session, mailer.last_token(), now=T0 + timedelta(minutes=5))

    new_hash = await _hash(db_session, user_id)
    assert new_hash != old_hash
    assert new_hash.startswith("$argon2id$")
    assert (await _user(db_session)).email_verified_at == T0 + timedelta(minutes=5)
    for result in (first, second):
        row = await _session_row(db_session, result.session_id)
        assert row.revoked_at is not None
        assert row.revoked_reason == "password_reset"
        assert (
            await contract.authenticate(db_session, result.session_token, SETTINGS, now=T0) is None
        )
    with pytest.raises(InvalidCredentialsError):
        await _login(db_session, mailer)  # the old password is gone
    await _login(db_session, mailer, password=NEW_PASSWORD)
    assert len(await _events(db_session, AuthEventType.PASSWORD_RESET, user_id)) == 1


async def test_reset_keeps_an_existing_verification_date(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    await _forgot(db_session, mailer)

    await _reset(db_session, mailer.last_token(), now=T0 + timedelta(minutes=5))

    assert (await _user(db_session)).email_verified_at == T0


async def test_reset_token_is_single_use_and_superseded(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    await _forgot(db_session, mailer)
    first = mailer.last_token()
    await _forgot(db_session, mailer, now=T0 + timedelta(minutes=1))
    second = mailer.last_token()

    with pytest.raises(InvalidOrExpiredTokenError):
        await _reset(db_session, first, now=T0 + timedelta(minutes=2))
    await _reset(db_session, second, now=T0 + timedelta(minutes=2))
    with pytest.raises(InvalidOrExpiredTokenError):
        await _reset(db_session, second, "Another-Passw0rd-Zebra", now=T0 + timedelta(minutes=3))

    await _login(db_session, mailer, password=NEW_PASSWORD)


async def test_reset_token_expires_after_30_minutes(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    await _forgot(db_session, mailer)
    token = mailer.last_token()

    with pytest.raises(InvalidOrExpiredTokenError):
        await _reset(db_session, token, now=T0 + timedelta(minutes=30, seconds=1))
    await _reset(db_session, token, now=T0 + timedelta(minutes=29, seconds=59))


async def test_reset_rejects_weak_password_and_keeps_token_usable(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    login = await _login(db_session, mailer)
    await _forgot(db_session, mailer)
    token = mailer.last_token()
    old_hash = await _hash(db_session, login.user.id)

    for weak, message in (
        ("short", "Password must be at least 12 characters"),
        (f"xx{EMAIL}xx", "Password must not contain your email"),
    ):
        with pytest.raises(WeakPasswordError) as raised:
            await _reset(db_session, token, weak)
        assert str(raised.value) == message

    assert (await _token_row(db_session, token)).used_at is None
    assert await _hash(db_session, login.user.id) == old_hash
    assert (await _session_row(db_session, login.session_id)).revoked_at is None
    await _reset(db_session, token)


async def test_reset_with_bad_tokens_changes_nothing(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)
    unused_verification = mailer.last_token()  # a VERIFY_EMAIL token, never consumed
    user_id = (await _user(db_session)).id
    await db_session.execute(update(User).where(User.id == user_id).values(email_verified_at=T0))
    login = await _login(db_session, mailer)
    await _forgot(db_session, mailer)
    superseded = mailer.last_token()
    await _forgot(db_session, mailer, now=T0 + timedelta(minutes=1))
    latest = mailer.last_token()
    hash_before = await _hash(db_session, user_id)
    superseded_at = (await _token_row(db_session, superseded)).used_at

    for token, when in (
        ("mht_" + "x" * 43, T0),  # unknown
        ("garbage", T0),
        ("", T0),
        (superseded, T0 + timedelta(minutes=2)),  # used by the newer request
        (latest, T0 + timedelta(minutes=31)),  # expired
        (unused_verification, T0),  # right shape, wrong purpose
    ):
        with pytest.raises(InvalidOrExpiredTokenError):
            await _reset(db_session, token, "Another-Passw0rd-Zebra", now=when)

    assert await _hash(db_session, user_id) == hash_before
    assert (await _session_row(db_session, login.session_id)).revoked_at is None
    assert (await _token_row(db_session, latest)).used_at is None
    assert (await _token_row(db_session, unused_verification)).used_at is None
    assert (await _token_row(db_session, superseded)).used_at == superseded_at
    assert not await _events(db_session, AuthEventType.PASSWORD_RESET, user_id)

    await _reset(db_session, latest, now=T0 + timedelta(minutes=2))
    used_hash = await _hash(db_session, user_id)
    with pytest.raises(InvalidOrExpiredTokenError):  # a used token
        await _reset(db_session, latest, "Another-Passw0rd-Zebra", now=T0 + timedelta(minutes=3))
    assert await _hash(db_session, user_id) == used_hash
    assert len(await _events(db_session, AuthEventType.PASSWORD_RESET, user_id)) == 1


async def test_reset_with_an_expired_token_that_is_the_latest_changes_nothing(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    login = await _login(db_session, mailer)
    await _forgot(db_session, mailer)
    token = mailer.last_token()
    old_hash = await _hash(db_session, login.user.id)

    with pytest.raises(InvalidOrExpiredTokenError):
        await _reset(db_session, token, now=T0 + timedelta(hours=1))

    assert await _hash(db_session, login.user.id) == old_hash
    assert (await _token_row(db_session, token)).used_at is None
    assert (await _session_row(db_session, login.session_id)).revoked_at is None


async def test_reset_token_of_a_suspended_user_is_rejected(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    await _forgot(db_session, mailer)
    token = mailer.last_token()
    user_id = (await _user(db_session)).id
    old_hash = await _hash(db_session, user_id)
    await db_session.execute(
        update(User).where(User.id == user_id).values(status=UserStatus.SUSPENDED)
    )

    with pytest.raises(InvalidOrExpiredTokenError):
        await _reset(db_session, token)

    assert await _hash(db_session, user_id) == old_hash
    assert (await _token_row(db_session, token)).used_at is None


async def test_reset_creates_the_password_of_a_user_without_one(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    user = await _user(db_session)
    await db_session.execute(delete(UserPassword).where(UserPassword.user_id == user.id))
    await _forgot(db_session, mailer)

    await _reset(db_session, mailer.last_token())

    await _login(db_session, mailer, password=NEW_PASSWORD)


# ----------------------------------------------------------------------- change


async def test_change_requires_current_password_and_counts_failures(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    login = await _login(db_session, mailer)
    key = throttle_key("login-account", EMAIL)
    old_hash = await _hash(db_session, login.user.id)

    with pytest.raises(InvalidCredentialsError) as wrong:
        await contract.change_password(
            db_session, _auth(login), WRONG, NEW_PASSWORD, META, SETTINGS, now=T0
        )

    assert wrong.value.code == "invalid_credentials"
    assert await _failures(db_session, key) == 1
    assert await _hash(db_session, login.user.id) == old_hash
    assert (await _session_row(db_session, login.session_id)).revoked_at is None
    for _ in range(4):
        with pytest.raises(InvalidCredentialsError):
            await contract.change_password(
                db_session, _auth(login), WRONG, NEW_PASSWORD, META, SETTINGS, now=T0
            )
    # Five failures block the account for the login too.
    with pytest.raises(TooManyAttemptsError):
        await _login(db_session, mailer, now=T0 + timedelta(seconds=10))


async def test_change_blocked_account_raises_without_verifying_the_password(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    login = await _login(db_session, mailer)
    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            await contract.change_password(
                db_session, _auth(login), WRONG, NEW_PASSWORD, META, SETTINGS, now=T0
            )
    key = throttle_key("login-account", EMAIL)

    def forbidden(*_args: object) -> object:
        raise AssertionError("the password must not be verified while blocked")

    monkeypatch.setattr(auth, "verify_password", forbidden)
    monkeypatch.setattr(auth, "verify_dummy", forbidden)

    with pytest.raises(TooManyAttemptsError) as blocked:
        await contract.change_password(
            db_session,
            _auth(login),
            PASSWORD,  # the right one
            NEW_PASSWORD,
            META,
            SETTINGS,
            now=T0 + timedelta(seconds=10),
        )

    assert blocked.value.retry_after_seconds == 50
    assert await _failures(db_session, key) == 5  # a blocked attempt records nothing
    monkeypatch.undo()
    await contract.change_password(
        db_session,
        _auth(login),
        PASSWORD,
        NEW_PASSWORD,
        META,
        SETTINGS,
        now=T0 + timedelta(minutes=2),
    )


async def test_change_rejects_weak_new_password_without_consuming_anything(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    login = await _login(db_session, mailer)
    other = await _login(db_session, mailer)
    old_hash = await _hash(db_session, login.user.id)

    with pytest.raises(WeakPasswordError):
        await contract.change_password(
            db_session, _auth(login), PASSWORD, "short", META, SETTINGS, now=T0
        )

    assert await _hash(db_session, login.user.id) == old_hash
    assert await _failures(db_session, throttle_key("login-account", EMAIL)) is None
    assert (await _session_row(db_session, other.session_id)).revoked_at is None
    assert (await _session_row(db_session, login.session_id)).revoked_at is None
    assert not await _events(db_session, AuthEventType.PASSWORD_CHANGED, login.user.id)


async def test_change_revokes_other_sessions_only(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    first = await _login(db_session, mailer)
    second = await _login(db_session, mailer)
    current = await _login(db_session, mailer)

    await contract.change_password(
        db_session, _auth(current), PASSWORD, NEW_PASSWORD, META, SETTINGS, now=T0
    )

    for result in (first, second):
        row = await _session_row(db_session, result.session_id)
        assert row.revoked_at is not None
        assert row.revoked_reason == "password_changed"
    assert (await _session_row(db_session, current.session_id)).revoked_at is None
    assert (
        await contract.authenticate(db_session, current.session_token, SETTINGS, now=T0) is not None
    )
    assert (await _hash(db_session, current.user.id)).startswith("$argon2id$")
    with pytest.raises(InvalidCredentialsError):
        await _login(db_session, mailer)
    await _login(db_session, mailer, password=NEW_PASSWORD)
    assert len(await _events(db_session, AuthEventType.PASSWORD_CHANGED, current.user.id)) == 1


# --------------------------------------------------------------- no secrets leaked


async def test_no_password_token_or_hash_in_events_or_logs(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth.logger, "disabled", False)
    caplog.set_level(logging.DEBUG)
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    login = await _login(db_session, mailer)
    await _forgot(db_session, mailer)
    reset_token = mailer.last_token()
    await _forgot(db_session, FakeMailer(fail=True), now=T0 + timedelta(minutes=1))
    await _forgot(db_session, mailer, now=T0 + timedelta(minutes=2))
    reset_token = mailer.last_token()
    with pytest.raises(WeakPasswordError):
        await _reset(db_session, reset_token, "short", now=T0 + timedelta(minutes=3))
    await _reset(db_session, reset_token, NEW_PASSWORD, now=T0 + timedelta(minutes=3))
    new_login = await _login(db_session, mailer, password=NEW_PASSWORD)
    with pytest.raises(InvalidCredentialsError):
        await contract.change_password(
            db_session, _auth(new_login), WRONG, "Yet-Another-Passw0rd", META, SETTINGS, now=T0
        )
    await contract.change_password(
        db_session, _auth(new_login), NEW_PASSWORD, "Yet-Another-Passw0rd", META, SETTINGS, now=T0
    )

    user_id = login.user.id
    hashes = [await _hash(db_session, user_id)]
    rows = (
        (await db_session.execute(select(AuthEvent).where(AuthEvent.user_id == user_id)))
        .scalars()
        .all()
    )
    assert rows
    blob = json.dumps([row.data for row in rows])
    secrets = [
        PASSWORD,
        NEW_PASSWORD,
        WRONG,
        "Yet-Another-Passw0rd",
        reset_token,
        login.session_token,
        new_login.session_token,
        "mht_",
        "mhs_",
        "$argon2",
        *hashes,
    ]
    for secret in secrets:
        assert secret not in blob
        assert secret not in caplog.text


# ------------------------------------------------------------------ concurrency
#
# Lock order (see auth.py): throttle rows -> users -> auth_one_time_tokens -> auth_sessions
# -> auth_events. Every path that revokes sessions locks the user first.


@dataclass
class _World:
    engine: AsyncEngine
    email: str
    ip: str
    user_id: UUID
    sessions: list[LoginResult]
    mailer: FakeMailer


def _keys(email: str, ip: str) -> list[str]:
    return [
        throttle_key(scope, ip) if scope.endswith("-ip") else throttle_key(scope, email)
        for scope in (
            "register-ip",
            "login-ip",
            "forgot-ip",
            "login-account",
            "forgot-account",
        )
    ]


async def _purge(engine: AsyncEngine, email: str, keys: list[str]) -> None:
    async with AsyncSession(engine) as session:
        user_ids = select(User.id).where(User.email == email)
        await session.execute(
            delete(AuthOneTimeToken).where(AuthOneTimeToken.user_id.in_(user_ids))
        )
        await session.execute(delete(AuthEvent).where(AuthEvent.user_id.in_(user_ids)))
        await session.execute(delete(AuthSession).where(AuthSession.user_id.in_(user_ids)))
        await session.execute(delete(UserPassword).where(UserPassword.user_id.in_(user_ids)))
        await session.execute(delete(User).where(User.email == email))
        await session.execute(delete(AuthThrottle).where(AuthThrottle.key.in_(keys)))
        await session.commit()


async def _world(engine: AsyncEngine, ip: str, sessions: int = 3) -> _World:
    email = f"{uuid4()}@mail.com"
    mailer = FakeMailer()
    meta = _meta(ip)
    async with AsyncSession(engine) as session:
        await register_and_deliver(
            session,
            mailer,
            Register(email=email, password=PASSWORD, display_name="Ana"),
            meta,
            SETTINGS,
            now=T0,
        )
    async with AsyncSession(engine) as session:
        await contract.verify_email(session, mailer.last_token(), now=T0)
    results = []
    for _ in range(sessions):
        async with AsyncSession(engine) as session:
            results.append(
                await contract.login(
                    session, mailer, email, PASSWORD, SessionClient.WEB, meta, SETTINGS, now=T0
                )
            )
    async with AsyncSession(engine) as session:
        user_id = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
    return _World(engine, email, ip, user_id, results, mailer)


async def _request_reset(world: _World) -> str:
    async with AsyncSession(world.engine) as session:
        await forgot_and_deliver(
            session, world.mailer, world.email, _meta(world.ip), SETTINGS, now=T0
        )
    return world.mailer.last_token()


def _pause_after_session_update(session: AsyncSession, paused: asyncio.Event) -> None:
    """After its first ``UPDATE auth_sessions``, hold the transaction open for 0.5 s."""
    original = session.execute
    done = False

    async def execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal done
        result = await original(statement, *args, **kwargs)
        if not done and str(statement).startswith("UPDATE auth_sessions"):
            done = True
            paused.set()
            await asyncio.sleep(0.5)
        return result

    session.execute = execute  # type: ignore[method-assign]


async def _active_sessions(engine: AsyncEngine, user_id: UUID) -> int:
    async with AsyncSession(engine) as session:
        return (
            await session.execute(
                select(func.count())
                .select_from(AuthSession)
                .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            )
        ).scalar_one()


async def _unused_reset_tokens(engine: AsyncEngine, user_id: UUID) -> int:
    async with AsyncSession(engine) as session:
        return (
            await session.execute(
                select(func.count())
                .select_from(AuthOneTimeToken)
                .where(
                    AuthOneTimeToken.user_id == user_id,
                    AuthOneTimeToken.purpose == OneTimeTokenPurpose.RESET_PASSWORD,
                    AuthOneTimeToken.used_at.is_(None),
                )
            )
        ).scalar_one()


async def _can_login(world: _World, password: str) -> bool:
    async with AsyncSession(world.engine) as session:
        try:
            await contract.login(
                session,
                world.mailer,
                world.email,
                password,
                SessionClient.WEB,
                _meta(world.ip),
                SETTINGS,
                now=T0 + timedelta(hours=3),
            )
        except InvalidCredentialsError:
            return False
        return True


async def _revoke_via_logout(session: AsyncSession, world: _World) -> None:
    await contract.logout(session, _auth(world.sessions[0]), META)


async def _revoke_via_revoke_session(session: AsyncSession, world: _World) -> None:
    # SessionNotFoundError: reset got there first, so there is nothing left to revoke.
    with contextlib.suppress(contract.SessionNotFoundError):
        await contract.revoke_session(
            session, _auth(world.sessions[0]), world.sessions[1].session_id, META
        )


async def _revoke_via_revoke_others(session: AsyncSession, world: _World) -> None:
    await contract.revoke_other_sessions(session, _auth(world.sessions[0]), META)


_REVOKERS: dict[str, Callable[[AsyncSession, _World], Awaitable[None]]] = {
    "logout": _revoke_via_logout,
    "revoke_session": _revoke_via_revoke_session,
    "revoke_other_sessions": _revoke_via_revoke_others,
}


@pytest.mark.parametrize("revoker", list(_REVOKERS))
async def test_reset_after_a_paused_session_revoker_does_not_deadlock(revoker: str) -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ip = "10.80.0.1"
    world = None
    email = ""
    try:
        world = await _world(engine, ip)
        email = world.email
        token = await _request_reset(world)
        paused = asyncio.Event()

        async def revoke() -> None:
            async with AsyncSession(engine) as session:
                _pause_after_session_update(session, paused)
                await _REVOKERS[revoker](session, world)

        async def reset() -> None:
            await paused.wait()
            async with AsyncSession(engine) as session:
                await contract.reset_password(session, token, NEW_PASSWORD, META, now=T0)

        await asyncio.wait_for(asyncio.gather(revoke(), reset()), 15)

        assert await _active_sessions(engine, world.user_id) == 0
        assert await _can_login(world, NEW_PASSWORD)
    finally:
        await _purge(engine, email, _keys(email, ip))
        await engine.dispose()


@pytest.mark.parametrize("revoker", list(_REVOKERS))
async def test_session_revoker_after_a_paused_reset_does_not_deadlock(revoker: str) -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ip = "10.80.0.2"
    world = None
    email = ""
    try:
        world = await _world(engine, ip)
        email = world.email
        token = await _request_reset(world)
        paused = asyncio.Event()

        async def reset() -> None:
            async with AsyncSession(engine) as session:
                _pause_after_session_update(session, paused)
                await contract.reset_password(session, token, NEW_PASSWORD, META, now=T0)

        async def revoke() -> None:
            await paused.wait()
            async with AsyncSession(engine) as session:
                await _REVOKERS[revoker](session, world)

        await asyncio.wait_for(asyncio.gather(reset(), revoke()), 15)

        assert await _active_sessions(engine, world.user_id) == 0
        assert await _can_login(world, NEW_PASSWORD)
    finally:
        await _purge(engine, email, _keys(email, ip))
        await engine.dispose()


@pytest.mark.parametrize("revoker", list(_REVOKERS))
async def test_change_racing_a_session_revoker_does_not_deadlock(revoker: str) -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ip = "10.80.0.3"
    world = None
    email = ""
    try:
        world = await _world(engine, ip)
        email = world.email
        paused = asyncio.Event()

        async def revoke() -> None:
            async with AsyncSession(engine) as session:
                _pause_after_session_update(session, paused)
                await _REVOKERS[revoker](session, world)

        async def change() -> None:
            await paused.wait()
            async with AsyncSession(engine) as session:
                await contract.change_password(
                    session,
                    _auth(world.sessions[2]),
                    PASSWORD,
                    NEW_PASSWORD,
                    META,
                    SETTINGS,
                    now=T0,
                )

        await asyncio.wait_for(asyncio.gather(revoke(), change()), 15)

        assert await _can_login(world, NEW_PASSWORD)
    finally:
        await _purge(engine, email, _keys(email, ip))
        await engine.dispose()


async def test_two_resets_with_the_same_token_in_parallel_succeed_once() -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ip = "10.80.0.4"
    email = ""
    try:
        world = await _world(engine, ip)
        email = world.email
        token = await _request_reset(world)
        passwords = ["First-Walrus-Passw0rd1", "Second-Walrus-Passw0rd2"]

        async def reset(password: str) -> None:
            async with AsyncSession(engine) as session:
                await contract.reset_password(session, token, password, META, now=T0)

        results = await asyncio.wait_for(
            asyncio.gather(*(reset(p) for p in passwords), return_exceptions=True), 15
        )

        succeeded = [p for p, r in zip(passwords, results, strict=True) if r is None]
        failed = [r for r in results if r is not None]
        assert len(succeeded) == 1
        assert len(failed) == 1
        assert isinstance(failed[0], InvalidOrExpiredTokenError)
        assert await _can_login(world, succeeded[0])
        assert await _active_sessions(engine, world.user_id) >= 0
        async with AsyncSession(engine) as session:
            events = await _events(session, AuthEventType.PASSWORD_RESET, world.user_id)
            assert len(events) == 1
    finally:
        await _purge(engine, email, _keys(email, ip))
        await engine.dispose()


async def test_reset_racing_forgot_leaves_a_consistent_outcome() -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ip = "10.80.0.5"
    email = ""
    try:
        world = await _world(engine, ip)
        email = world.email
        old_token = await _request_reset(world)
        late_mailer = FakeMailer()

        async def reset() -> str | None:
            async with AsyncSession(engine) as session:
                try:
                    await contract.reset_password(session, old_token, NEW_PASSWORD, META, now=T0)
                except InvalidOrExpiredTokenError:
                    return "rejected"
            return None

        async def forgot() -> None:
            async with AsyncSession(engine) as session:
                await forgot_and_deliver(
                    session, late_mailer, world.email, _meta(ip), SETTINGS, now=T0
                )

        outcome, _ = await asyncio.wait_for(asyncio.gather(reset(), forgot()), 15)

        assert await _unused_reset_tokens(engine, world.user_id) == 1  # only the new one
        new_token = late_mailer.last_token()
        assert new_token != old_token
        if outcome is None:  # reset won: the password changed and every session is gone
            assert await _can_login(world, NEW_PASSWORD)
            assert await _active_sessions(engine, world.user_id) == 1  # the login just made
        else:  # forgot superseded the old token first
            assert await _can_login(world, PASSWORD)
        async with AsyncSession(engine) as session:
            await contract.reset_password(
                session, new_token, "Final-Walrus-Passw0rd3", META, now=T0
            )
        assert await _unused_reset_tokens(engine, world.user_id) == 0
    finally:
        await _purge(engine, email, _keys(email, ip))
        await engine.dispose()


# ------------------------------------------- login in flight during reset / change


def _pause_login_after_throttle_clear(
    session: AsyncSession, paused: asyncio.Event, resume: asyncio.Event
) -> None:
    """Right after the login verified the password and cleared its throttle, wait for ``resume``."""
    original = session.execute
    done = False

    async def execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal done
        result = await original(statement, *args, **kwargs)
        if not done and str(statement).startswith("DELETE FROM auth_throttles"):
            done = True
            paused.set()
            await resume.wait()
        return result

    session.execute = execute  # type: ignore[method-assign]


async def _make_hash_outdated(engine: AsyncEngine, user_id: UUID) -> None:
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
    async with AsyncSession(engine) as session:
        await session.execute(
            update(UserPassword).where(UserPassword.user_id == user_id).values(password_hash=weak)
        )
        await session.commit()


@pytest.mark.parametrize("operation", ["reset", "change"])
@pytest.mark.parametrize("outdated_hash", [False, True])
async def test_login_in_flight_during_reset_keeps_no_session_or_old_password(
    operation: str, outdated_hash: bool
) -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ip = f"10.81.0.{(1 if operation == 'reset' else 3) + int(outdated_hash)}"
    email = ""
    try:
        world = await _world(engine, ip, sessions=1)
        email = world.email
        if outdated_hash:
            await _make_hash_outdated(engine, world.user_id)
        token = await _request_reset(world) if operation == "reset" else ""
        paused = asyncio.Event()
        resume = asyncio.Event()

        async def login() -> None:
            async with AsyncSession(engine) as session:
                _pause_login_after_throttle_clear(session, paused, resume)
                await contract.login(
                    session,
                    world.mailer,
                    world.email,
                    PASSWORD,
                    SessionClient.WEB,
                    _meta(ip),
                    SETTINGS,
                    now=T0,
                )

        async def change() -> None:
            await paused.wait()
            try:
                async with AsyncSession(engine) as session:
                    if operation == "reset":
                        await contract.reset_password(session, token, NEW_PASSWORD, META, now=T0)
                    else:
                        await contract.change_password(
                            session,
                            _auth(world.sessions[0]),
                            PASSWORD,
                            NEW_PASSWORD,
                            META,
                            SETTINGS,
                            now=T0,
                        )
            finally:
                resume.set()

        login_result, change_result = await asyncio.wait_for(
            asyncio.gather(login(), change(), return_exceptions=True), 15
        )

        assert change_result is None
        assert isinstance(login_result, InvalidCredentialsError)
        expected = 0 if operation == "reset" else 1  # change keeps the session that made it
        assert await _active_sessions(engine, world.user_id) == expected
        assert not await _can_login(world, PASSWORD)
        assert await _can_login(world, NEW_PASSWORD)
    finally:
        await _purge(engine, email, _keys(email, ip))
        await engine.dispose()


# ------------------------------------------------- atomic forgot-password throttles


async def test_parallel_forgot_for_one_account_from_8_ips_sends_exactly_3_emails() -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ips = [f"10.82.0.{n}" for n in range(1, 9)]
    email = ""
    try:
        world = await _world(engine, "10.82.1.1", sessions=0)
        email = world.email
        mailer = FakeMailer()

        async def forgot(ip: str) -> None:
            async with AsyncSession(engine) as session:
                await forgot_and_deliver(session, mailer, world.email, _meta(ip), SETTINGS, now=T0)

        await asyncio.wait_for(asyncio.gather(*(forgot(ip) for ip in ips)), 15)

        assert len(_reset_mails(mailer)) == 3
        assert await _unused_reset_tokens(engine, world.user_id) == 1
    finally:
        keys = [*_keys(email, "10.82.1.1"), *(throttle_key("forgot-ip", ip) for ip in ips)]
        await _purge(engine, email, keys)
        await engine.dispose()


async def test_parallel_forgot_from_one_ip_sends_exactly_10_emails() -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    shared_ip = "10.83.9.9"
    worlds: list[_World] = []
    try:
        for n in range(12):
            worlds.append(await _world(engine, f"10.83.0.{n}", sessions=0))
        mailer = FakeMailer()

        async def forgot(world: _World) -> None:
            async with AsyncSession(engine) as session:
                await forgot_and_deliver(
                    session, mailer, world.email, _meta(shared_ip), SETTINGS, now=T0
                )

        await asyncio.wait_for(asyncio.gather(*(forgot(w) for w in worlds)), 30)

        assert len(_reset_mails(mailer)) == 10
        async with AsyncSession(engine) as session:
            assert await _failures(session, throttle_key("forgot-ip", shared_ip)) == 10
    finally:
        for w in worlds:
            await _purge(engine, w.email, _keys(w.email, w.ip))
        await _purge(engine, "", [throttle_key("forgot-ip", shared_ip)])
        await engine.dispose()
