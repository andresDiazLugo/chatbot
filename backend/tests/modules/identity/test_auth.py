import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.modules.identity import auth, contract
from app.modules.identity.contract import (
    AuthenticatedUser,
    AuthEventType,
    EmailNotVerifiedError,
    InvalidCredentialsError,
    InvalidOrExpiredTokenError,
    LoginResult,
    OneTimeTokenPurpose,
    Register,
    RequestMeta,
    SessionClient,
    SessionNotFoundError,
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
from app.modules.identity.throttle import policies, record_failure, throttle_key
from app.modules.identity.tokens import hash_token
from tests.fakes.mailer import FakeMailer, register_and_deliver

pytestmark = pytest.mark.integration

T0 = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)
PASSWORD = "Tr1cky-Lantern-Quokka"
EMAIL = "ana@mail.com"
META = RequestMeta(ip_address="10.0.0.1", user_agent="pytest")
SETTINGS = get_settings()


def _meta(ip: str | None) -> RequestMeta:
    return RequestMeta(ip_address=ip, user_agent="pytest")


def _register_data(email: str = EMAIL, password: str = PASSWORD) -> Register:
    return Register(email=email, password=password, display_name="Ana")


async def _register(
    db: AsyncSession,
    mailer: FakeMailer,
    email: str = EMAIL,
    password: str = PASSWORD,
    meta: RequestMeta = META,
    now: datetime = T0,
) -> None:
    await register_and_deliver(db, mailer, _register_data(email, password), meta, SETTINGS, now=now)


async def _verified(
    db: AsyncSession, mailer: FakeMailer, email: str = EMAIL, now: datetime = T0
) -> None:
    await _register(db, mailer, email, now=now)
    await contract.verify_email(db, mailer.last_token(), now=now)


async def _login(
    db: AsyncSession,
    mailer: FakeMailer,
    email: str = EMAIL,
    password: str = PASSWORD,
    meta: RequestMeta = META,
    now: datetime = T0,
    client: SessionClient = SessionClient.WEB,
) -> LoginResult:
    return await contract.login(db, mailer, email, password, client, meta, SETTINGS, now=now)


async def _user(db: AsyncSession, email: str = EMAIL) -> User:
    result = await db.execute(
        select(User).where(User.email == email).execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def _events(db: AsyncSession, type_: AuthEventType) -> list[AuthEvent]:
    result = await db.execute(
        select(AuthEvent).where(AuthEvent.type == type_).execution_options(populate_existing=True)
    )
    return list(result.scalars())


async def _session_row(db: AsyncSession, session_id: UUID) -> AuthSession:
    result = await db.execute(
        select(AuthSession)
        .where(AuthSession.id == session_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


def _auth(result: LoginResult) -> AuthenticatedUser:
    return AuthenticatedUser(user_id=result.user.id, session_id=result.session_id)


async def _count_users(db: AsyncSession, email: str) -> int:
    return (
        await db.execute(select(func.count()).select_from(User).where(User.email == email))
    ).one()[0]


# ---------------------------------------------------------------- registration


async def test_register_creates_unverified_user_and_sends_verification(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()

    await _register(db_session, mailer)

    user = await _user(db_session)
    assert user.email_verified_at is None
    assert user.status == UserStatus.ACTIVE
    password = await db_session.get(UserPassword, user.id)
    assert password is not None
    assert password.password_hash.startswith("$argon2id$")
    assert [m.to for m in mailer.sent] == [EMAIL]
    assert mailer.sent[0].subject == "Verificá tu email"
    token = (
        await db_session.execute(
            select(AuthOneTimeToken).where(
                AuthOneTimeToken.token_hash == hash_token(mailer.last_token())
            )
        )
    ).scalar_one()
    assert token.purpose == OneTimeTokenPurpose.VERIFY_EMAIL
    assert token.user_id == user.id
    assert token.expires_at == T0 + timedelta(hours=24)
    assert token.used_at is None
    assert len(await _events(db_session, AuthEventType.REGISTERED)) >= 1


async def test_register_existing_unverified_resends_verification(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)
    first = mailer.last_token()
    original = await db_session.get(UserPassword, (await _user(db_session)).id)
    assert original is not None
    original_hash = original.password_hash

    await _register(
        db_session, mailer, password="Another-Passw0rd-Zebra", now=T0 + timedelta(minutes=1)
    )

    assert len(mailer.sent) == 2
    assert mailer.sent[1].subject == "Verificá tu email"
    assert await _count_users(db_session, EMAIL) == 1
    await db_session.refresh(original)
    assert original.password_hash == original_hash  # a stranger cannot change the password
    with pytest.raises(InvalidOrExpiredTokenError):
        await contract.verify_email(db_session, first, now=T0 + timedelta(minutes=2))
    await contract.verify_email(db_session, mailer.last_token(), now=T0 + timedelta(minutes=2))


async def test_register_existing_verified_sends_notice_and_creates_nothing(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    user_id = (await _user(db_session)).id
    tokens_before = (
        await db_session.execute(
            select(func.count())
            .select_from(AuthOneTimeToken)
            .where(AuthOneTimeToken.user_id == user_id)
        )
    ).one()[0]

    await _register(db_session, mailer, password="Another-Passw0rd-Zebra")

    assert len(mailer.sent) == 2
    assert mailer.sent[1].subject == "Ya tenés una cuenta"
    assert mailer.sent[1].to == EMAIL
    assert "#token=" not in mailer.sent[1].text
    assert await _count_users(db_session, EMAIL) == 1
    tokens_after = (
        await db_session.execute(
            select(func.count())
            .select_from(AuthOneTimeToken)
            .where(AuthOneTimeToken.user_id == user_id)
        )
    ).one()[0]
    assert tokens_after == tokens_before
    await _login(db_session, mailer)  # the original password still works


async def test_register_rejects_weak_password_before_looking_up_the_email(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    sent_before = len(mailer.sent)

    with pytest.raises(WeakPasswordError) as existing:
        await _register(db_session, mailer, EMAIL, "short")
    with pytest.raises(WeakPasswordError) as new:
        await _register(db_session, mailer, "new@mail.com", "short")

    assert str(existing.value) == str(new.value) == "Password must be at least 12 characters"
    assert len(mailer.sent) == sent_before
    assert await _count_users(db_session, "new@mail.com") == 0


async def test_register_over_ip_limit_returns_silently_without_mail(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    emails = [f"user{i}@mail.com" for i in range(11)]

    for email in emails[:10]:  # exactly 10 per hour are allowed
        await _register(db_session, mailer, email)
    assert len(mailer.sent) == 10

    await _register(db_session, mailer, emails[10])  # the 11th: no error, no mail, no user

    assert len(mailer.sent) == 10
    assert await _count_users(db_session, emails[10]) == 0
    assert await _count_users(db_session, emails[9]) == 1

    # The window ends one hour after its first failure.
    await _register(db_session, mailer, emails[10], now=T0 + timedelta(hours=1, seconds=1))
    assert len(mailer.sent) == 11


async def test_mail_failure_does_not_change_the_answer(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Alembic's fileConfig (migration tests) disables loggers that already exist.
    monkeypatch.setattr(auth.logger, "disabled", False)
    caplog.set_level(logging.DEBUG)
    mailer = FakeMailer(fail=True)

    await _register(db_session, mailer)  # does not raise

    user = await _user(db_session)
    failures = [
        e
        for e in await _events(db_session, AuthEventType.EMAIL_SEND_FAILED)
        if e.user_id == user.id
    ]
    assert len(failures) == 1
    assert "mht_" not in json.dumps(failures[0].data)
    assert "mht_" not in caplog.text
    assert PASSWORD not in caplog.text
    assert any("email" in record.getMessage().lower() for record in caplog.records)
    assert mailer.sent == []


# ---------------------------------------------------------------- verification


async def test_verify_email_marks_verified_and_token_is_single_use(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)
    token = mailer.last_token()

    await contract.verify_email(db_session, token, now=T0 + timedelta(minutes=5))

    assert (await _user(db_session)).email_verified_at == T0 + timedelta(minutes=5)
    with pytest.raises(InvalidOrExpiredTokenError):
        await contract.verify_email(db_session, token, now=T0 + timedelta(minutes=6))
    with pytest.raises(InvalidOrExpiredTokenError):
        await contract.verify_email(db_session, "mht_unknown", now=T0)
    assert len(await _events(db_session, AuthEventType.EMAIL_VERIFIED)) >= 1


async def test_verification_token_expires_after_24_hours(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)
    token = mailer.last_token()

    with pytest.raises(InvalidOrExpiredTokenError):
        await contract.verify_email(db_session, token, now=T0 + timedelta(hours=24, seconds=1))
    assert (await _user(db_session)).email_verified_at is None

    await contract.verify_email(db_session, token, now=T0 + timedelta(hours=23, minutes=59))
    assert (await _user(db_session)).email_verified_at is not None


# ----------------------------------------------------------------------- login


async def test_login_success_returns_token_whose_hash_is_stored(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)

    result = await _login(db_session, mailer, meta=_meta("10.0.0.7"))

    assert result.session_token.startswith("mhs_")
    assert result.expires_at == T0 + timedelta(days=60)
    assert result.user.email == EMAIL
    row = await _session_row(db_session, result.session_id)
    assert row.token_hash == hash_token(result.session_token)
    assert row.token_hash != result.session_token
    assert row.user_id == result.user.id
    assert row.client == SessionClient.WEB
    assert row.expires_at == T0 + timedelta(days=60)
    assert row.last_seen_at == T0
    assert row.revoked_at is None
    assert str(row.ip_address) == "10.0.0.7"
    assert row.user_agent == "pytest"
    events = [
        e
        for e in await _events(db_session, AuthEventType.LOGIN_SUCCEEDED)
        if e.user_id == result.user.id
    ]
    assert len(events) == 1


async def test_login_unknown_email_runs_dummy_verification(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(auth, "verify_dummy", calls.append)

    with pytest.raises(InvalidCredentialsError):
        await _login(db_session, FakeMailer(), "nobody@mail.com")

    assert calls == [PASSWORD]


async def test_login_wrong_password_and_unknown_email_raise_the_same_error(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)

    with pytest.raises(InvalidCredentialsError) as wrong:
        await _login(db_session, mailer, password="Wrong-Passw0rd-Giraffe")
    with pytest.raises(InvalidCredentialsError) as unknown:
        await _login(db_session, mailer, "nobody@mail.com")

    assert type(wrong.value) is type(unknown.value)
    assert wrong.value.code == unknown.value.code == "invalid_credentials"
    assert str(wrong.value) == str(unknown.value)
    assert len([e for e in await _events(db_session, AuthEventType.LOGIN_FAILED)]) >= 2


async def test_login_unverified_with_right_password_raises_email_not_verified(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)

    with pytest.raises(InvalidCredentialsError):  # wrong password reveals nothing
        await _login(db_session, mailer, password="Wrong-Passw0rd-Giraffe")
    assert len(mailer.sent) == 1

    with pytest.raises(EmailNotVerifiedError):
        await _login(db_session, mailer)

    assert len(mailer.sent) == 2  # the verification email was resent
    assert mailer.sent[1].to == EMAIL
    await contract.verify_email(db_session, mailer.last_token(), now=T0)
    await _login(db_session, mailer)


async def test_login_suspended_user_is_invalid_credentials(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    await db_session.execute(
        update(User).where(User.email == EMAIL).values(status=UserStatus.SUSPENDED)
    )

    with pytest.raises(InvalidCredentialsError) as suspended:
        await _login(db_session, mailer)  # right password
    with pytest.raises(InvalidCredentialsError) as unknown:
        await _login(db_session, mailer, "nobody@mail.com")

    assert str(suspended.value) == str(unknown.value)


async def test_login_blocked_account_raises_too_many_attempts_without_checking_password(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            await _login(db_session, mailer, password="Wrong-Passw0rd-Giraffe")

    def forbidden(*_args: object) -> object:
        raise AssertionError("the password must not be verified while blocked")

    monkeypatch.setattr(auth, "verify_password", forbidden)
    monkeypatch.setattr(auth, "verify_dummy", forbidden)
    failures_before = (
        await db_session.execute(
            select(AuthThrottle.failures).where(
                AuthThrottle.key == throttle_key("login-account", EMAIL)
            )
        )
    ).scalar_one()

    with pytest.raises(TooManyAttemptsError) as blocked:
        await _login(db_session, mailer, now=T0 + timedelta(seconds=10))  # right password

    assert blocked.value.code == "too_many_attempts"
    assert blocked.value.retry_after_seconds == 50
    failures_after = (
        await db_session.execute(
            select(AuthThrottle.failures).where(
                AuthThrottle.key == throttle_key("login-account", EMAIL)
            )
        )
    ).scalar_one()
    assert failures_after == failures_before  # a blocked attempt records no failure
    assert len(await _events(db_session, AuthEventType.LOGIN_THROTTLED)) >= 1

    monkeypatch.undo()
    await _login(db_session, mailer, now=T0 + timedelta(seconds=61))  # the block is over


async def test_login_blocked_ip_raises_too_many_attempts(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    policy = policies(SETTINGS)["login-ip"]
    for _ in range(30):
        await record_failure(db_session, throttle_key("login-ip", "10.0.0.9"), policy, T0)

    def forbidden(*_args: object) -> object:
        raise AssertionError("the password must not be verified while blocked")

    monkeypatch.setattr(auth, "verify_password", forbidden)

    with pytest.raises(TooManyAttemptsError) as blocked:
        await _login(db_session, mailer, meta=_meta("10.0.0.9"), now=T0 + timedelta(minutes=1))

    assert blocked.value.retry_after_seconds == 14 * 60


async def test_login_rehashes_outdated_hash(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    user_id = (await _user(db_session)).id
    weak_hash = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
    await db_session.execute(
        update(UserPassword).where(UserPassword.user_id == user_id).values(password_hash=weak_hash)
    )

    await _login(db_session, mailer)

    stored = (
        await db_session.execute(
            select(UserPassword.password_hash)
            .where(UserPassword.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert stored != weak_hash
    assert stored.startswith("$argon2id$")
    await _login(db_session, mailer)  # the new hash verifies


async def test_needs_rehash_is_only_checked_after_a_successful_verify(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    calls: list[str] = []

    def spy(password_hash: str) -> bool:
        calls.append(password_hash)
        return False

    monkeypatch.setattr(auth, "needs_rehash", spy)

    with pytest.raises(InvalidCredentialsError):
        await _login(db_session, mailer, password="Wrong-Passw0rd-Giraffe")
    with pytest.raises(InvalidCredentialsError):
        await _login(db_session, mailer, "nobody@mail.com")
    assert calls == []

    await _login(db_session, mailer)
    assert len(calls) == 1


async def test_email_is_normalized_everywhere(db_session: AsyncSession) -> None:
    mailer = FakeMailer()

    await _register(db_session, mailer, " Ana@Mail.com ")
    await contract.verify_email(db_session, mailer.last_token(), now=T0)
    await _register(db_session, mailer, "ANA@mail.com")  # same account: notice, no new user

    assert await _count_users(db_session, EMAIL) == 1
    assert {m.to for m in mailer.sent} == {EMAIL}
    result = await _login(db_session, mailer, "ana@MAIL.com ")
    assert result.user.email == EMAIL
    # Failures with different spellings share one account counter.
    for spelling in ("ANA@mail.com", " ana@mail.com"):
        with pytest.raises(InvalidCredentialsError):
            await _login(db_session, mailer, spelling, "Wrong-Passw0rd-Giraffe")
    failures = (
        await db_session.execute(
            select(AuthThrottle.failures).where(
                AuthThrottle.key == throttle_key("login-account", EMAIL)
            )
        )
    ).scalar_one()
    assert failures == 2


async def test_password_is_normalized_with_nfkc_at_registration_and_login(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer, password="ﬁrst-Lantern-Quokka")
    await contract.verify_email(db_session, mailer.last_token(), now=T0)

    await _login(db_session, mailer, password="ﬁrst-Lantern-Quokka")
    await _login(db_session, mailer, password="first-Lantern-Quokka")


def test_register_rejects_emails_the_mailer_must_never_see() -> None:
    for bad in (
        "not an email",
        "a@b",
        "a@b.com\r\nBcc: x@y.com",
        "",
        "@mail.com",
        "a" * 250 + "@mail.com",
    ):
        with pytest.raises(ValidationError):
            Register(email=bad, password=PASSWORD, display_name="Ana")
    assert (
        Register(email=" Ana@Mail.com ", password=PASSWORD, display_name="Ana").email
        == " Ana@Mail.com "
    )


async def test_login_failure_canonicalises_the_ip(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)

    for ip in ("::1", "0:0:0:0:0:0:0:1", "0000::0001"):
        with pytest.raises(InvalidCredentialsError):
            await _login(db_session, mailer, password="Wrong-Passw0rd-Giraffe", meta=_meta(ip))
    with pytest.raises(InvalidCredentialsError):
        await _login(db_session, mailer, password="Wrong-Passw0rd-Giraffe", meta=_meta("not-an-ip"))

    shared = (
        await db_session.execute(
            select(AuthThrottle.failures).where(AuthThrottle.key == "login-ip:::1")
        )
    ).scalar_one()
    assert shared == 3
    invalid = (
        await db_session.execute(
            select(AuthThrottle.failures).where(AuthThrottle.key == "login-ip:unknown")
        )
    ).scalar_one()
    assert invalid == 1
    failed = await _events(db_session, AuthEventType.LOGIN_FAILED)
    stored_ips = {str(e.ip_address) if e.ip_address is not None else None for e in failed}
    assert {"::1", None} <= stored_ips
    assert all(ip in {"::1", None} or ip.startswith(("10.", "::")) for ip in stored_ips)
    assert "0:0:0:0:0:0:0:1" not in stored_ips


async def test_events_data_always_goes_through_sanitize(db_session: AsyncSession) -> None:
    await auth._record_event(
        db_session,
        AuthEventType.LOGIN_FAILED,
        None,
        META,
        {"password": "hunter2-hunter2", "note": "ok", "nested": {"session_token": "mhs_x"}},
    )
    await auth._record_event(db_session, AuthEventType.LOGGED_OUT, None, None, None)

    failed = [
        e
        for e in await _events(db_session, AuthEventType.LOGIN_FAILED)
        if e.data.get("note") == "ok"
    ]
    assert failed[0].data == {
        "password": "[redacted]",
        "note": "ok",
        "nested": {"session_token": "[redacted]"},
    }
    logged_out = await _events(db_session, AuthEventType.LOGGED_OUT)
    assert logged_out[-1].data == {}


# -------------------------------------------------------------------- sessions


async def test_authenticate_rejects_revoked_idle_and_absolute_expired(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)

    assert await contract.authenticate(db_session, "mhs_unknown", SETTINGS, now=T0) is None
    assert await contract.authenticate(db_session, "", SETTINGS, now=T0) is None

    revoked = await _login(db_session, mailer)
    ok = await contract.authenticate(
        db_session, revoked.session_token, SETTINGS, now=T0 + timedelta(minutes=1)
    )
    assert ok == AuthenticatedUser(user_id=revoked.user.id, session_id=revoked.session_id)
    await contract.logout(db_session, _auth(revoked), META)
    assert (
        await contract.authenticate(
            db_session, revoked.session_token, SETTINGS, now=T0 + timedelta(minutes=2)
        )
        is None
    )

    idle = await _login(db_session, mailer)
    assert (
        await contract.authenticate(
            db_session, idle.session_token, SETTINGS, now=T0 + timedelta(days=14, seconds=1)
        )
        is None
    )

    absolute = await _login(db_session, mailer)
    for days in (13, 26, 39, 52):  # kept alive by use
        assert (
            await contract.authenticate(
                db_session, absolute.session_token, SETTINGS, now=T0 + timedelta(days=days)
            )
            is not None
        )
    assert (
        await contract.authenticate(
            db_session, absolute.session_token, SETTINGS, now=T0 + timedelta(days=60, seconds=1)
        )
        is None
    )


async def test_authenticate_touches_last_seen_at_most_every_5_minutes(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    result = await _login(db_session, mailer)

    async def seen_at(now: datetime) -> datetime:
        assert (
            await contract.authenticate(db_session, result.session_token, SETTINGS, now=now)
            is not None
        )
        return (await _session_row(db_session, result.session_id)).last_seen_at

    assert await seen_at(T0 + timedelta(minutes=4)) == T0
    assert await seen_at(T0 + timedelta(minutes=5)) == T0 + timedelta(minutes=5)
    assert await seen_at(T0 + timedelta(minutes=7)) == T0 + timedelta(minutes=5)


async def test_logout_revokes_the_current_session_and_records_an_event(
    db_session: AsyncSession,
) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    result = await _login(db_session, mailer)

    await contract.logout(db_session, _auth(result), META)

    row = await _session_row(db_session, result.session_id)
    assert row.revoked_at is not None
    assert row.revoked_reason == "logout"
    assert [
        e
        for e in await _events(db_session, AuthEventType.LOGGED_OUT)
        if e.user_id == result.user.id
    ]


async def test_revoke_session_of_another_user_is_not_found(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer, EMAIL)
    await _verified(db_session, mailer, "bob@mail.com")
    ana = await _login(db_session, mailer, EMAIL)
    bob = await _login(db_session, mailer, "bob@mail.com")

    with pytest.raises(SessionNotFoundError):
        await contract.revoke_session(db_session, _auth(bob), ana.session_id, META)
    with pytest.raises(SessionNotFoundError):
        await contract.revoke_session(db_session, _auth(bob), uuid4(), META)
    assert await contract.authenticate(db_session, ana.session_token, SETTINGS, now=T0) is not None

    await contract.revoke_session(db_session, _auth(ana), ana.session_id, META)
    assert await contract.authenticate(db_session, ana.session_token, SETTINGS, now=T0) is None
    with pytest.raises(SessionNotFoundError):  # already revoked
        await contract.revoke_session(db_session, _auth(ana), ana.session_id, META)
    assert [
        e
        for e in await _events(db_session, AuthEventType.SESSION_REVOKED)
        if e.user_id == ana.user.id
    ]


async def test_revoke_other_sessions_keeps_the_current_one(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    first = await _login(db_session, mailer)
    second = await _login(db_session, mailer)
    current = await _login(db_session, mailer, meta=_meta("10.0.0.5"))

    revoked = await contract.revoke_other_sessions(db_session, _auth(current), META)

    assert revoked == 2
    assert await contract.authenticate(db_session, first.session_token, SETTINGS, now=T0) is None
    assert await contract.authenticate(db_session, second.session_token, SETTINGS, now=T0) is None
    assert (
        await contract.authenticate(db_session, current.session_token, SETTINGS, now=T0) is not None
    )
    listed = await contract.list_sessions(db_session, _auth(current), now=T0)
    assert [(s.id, s.current, s.ip_address, s.client) for s in listed] == [
        (current.session_id, True, "10.0.0.5", SessionClient.WEB)
    ]
    assert "token" not in json.dumps([s.model_dump(mode="json") for s in listed])


async def test_suspending_a_user_revokes_all_sessions(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _verified(db_session, mailer)
    first = await _login(db_session, mailer)
    second = await _login(db_session, mailer)

    await contract.suspend_user(db_session, first.user.id)

    assert (await _user(db_session)).status == UserStatus.SUSPENDED
    for result in (first, second):
        assert (
            await contract.authenticate(db_session, result.session_token, SETTINGS, now=T0) is None
        )
        assert (
            await _session_row(db_session, result.session_id)
        ).revoked_reason == "user_suspended"


async def test_no_password_or_token_in_events(db_session: AsyncSession) -> None:
    mailer = FakeMailer()
    await _register(db_session, mailer)
    verification = mailer.last_token()
    await contract.verify_email(db_session, verification, now=T0)
    with pytest.raises(InvalidCredentialsError):
        await _login(db_session, mailer, password="Wrong-Passw0rd-Giraffe")
    result = await _login(db_session, mailer)
    await contract.revoke_other_sessions(db_session, _auth(result), META)
    await contract.logout(db_session, _auth(result), META)

    user = await _user(db_session)
    rows = (
        (await db_session.execute(select(AuthEvent).where(AuthEvent.user_id == user.id)))
        .scalars()
        .all()
    )
    assert rows
    blob = json.dumps([row.data for row in rows])
    for secret in (
        PASSWORD,
        "Wrong-Passw0rd-Giraffe",
        verification,
        result.session_token,
        "mht_",
        "mhs_",
    ):
        assert secret not in blob


# ------------------------------------------------- concurrent one-time-token issuing


async def _purge_user(engine: AsyncEngine, email: str, throttle_keys: list[str]) -> None:
    async with AsyncSession(engine) as session:
        user_ids = select(User.id).where(User.email == email)
        await session.execute(
            delete(AuthOneTimeToken).where(AuthOneTimeToken.user_id.in_(user_ids))
        )
        await session.execute(delete(AuthEvent).where(AuthEvent.user_id.in_(user_ids)))
        await session.execute(delete(AuthSession).where(AuthSession.user_id.in_(user_ids)))
        await session.execute(delete(UserPassword).where(UserPassword.user_id.in_(user_ids)))
        await session.execute(delete(User).where(User.email == email))
        await session.execute(delete(AuthThrottle).where(AuthThrottle.key.in_(throttle_keys)))
        await session.commit()


async def _unused_tokens(engine: AsyncEngine, email: str) -> int:
    async with AsyncSession(engine) as session:
        return (
            await session.execute(
                select(func.count())
                .select_from(AuthOneTimeToken)
                .join(User, User.id == AuthOneTimeToken.user_id)
                .where(
                    User.email == email,
                    AuthOneTimeToken.purpose == OneTimeTokenPurpose.VERIFY_EMAIL,
                    AuthOneTimeToken.used_at.is_(None),
                )
            )
        ).scalar_one()


async def test_concurrent_registrations_leave_one_unused_verification_token() -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    email = f"{uuid4()}@mail.com"
    # One IP each: a shared throttle row would serialize the registrations.
    ips = [f"10.77.0.{n}" for n in range(1, 6)]
    keys = [throttle_key("register-ip", ip) for ip in ips]
    mailer = FakeMailer()

    async def register_once(ip: str) -> None:
        async with AsyncSession(engine) as session:
            await register_and_deliver(
                session, mailer, _register_data(email), _meta(ip), SETTINGS, now=T0
            )

    try:
        await _purge_user(engine, email, keys)
        await asyncio.gather(*(register_once(ip) for ip in ips))
        async with AsyncSession(engine) as session:
            assert await _count_users(session, email) == 1
            registered = (
                await session.execute(
                    select(func.count())
                    .select_from(AuthEvent)
                    .join(User, User.id == AuthEvent.user_id)
                    .where(User.email == email, AuthEvent.type == AuthEventType.REGISTERED)
                )
            ).scalar_one()
            assert registered == 1
        assert await _unused_tokens(engine, email) == 1
    finally:
        await _purge_user(engine, email, keys)
        await engine.dispose()


async def test_concurrent_token_issuing_leaves_one_unused_token() -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    email = f"{uuid4()}@mail.com"

    async with AsyncSession(engine) as session:
        user = User(
            display_name="Ana",
            email=email,
            locale="en",
            timezone="UTC",
            status=UserStatus.ACTIVE,
        )
        session.add(user)
        await session.flush()
        user_id = user.id
        await session.commit()

    async def issue() -> str:
        async with AsyncSession(engine) as session:
            token = await auth._issue_one_time_token(
                session, user_id, OneTimeTokenPurpose.VERIFY_EMAIL, now=T0
            )
            await session.commit()
            return token

    try:
        tokens = await asyncio.gather(*(issue() for _ in range(5)))
        assert len(set(tokens)) == 5
        assert await _unused_tokens(engine, email) == 1
    finally:
        await _purge_user(engine, email, [])
        await engine.dispose()


# ----------------------------------------- verify racing a new token (lock order)


_RACE_IP = "10.78.0.1"


async def _race_verify_against_issuer(
    issue: Callable[[AsyncEngine, str, UUID], Awaitable[None]],
) -> None:
    """Verify holds its first write lock for 0.5 s while ``issue`` runs for the same user.

    The pause comes right after the verification's first locking or writing statement
    (the user lock, or the token update in a wrong lock order), so the issuer starts
    while verification is mid-transaction. Neither may fail (no deadlock) and exactly
    one token stays unused.
    """
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    email = f"{uuid4()}@mail.com"
    keys = [throttle_key("register-ip", _RACE_IP)]

    async with AsyncSession(engine) as session:
        user = User(
            display_name="Ana",
            email=email,
            locale="en",
            timezone="UTC",
            status=UserStatus.ACTIVE,
        )
        session.add(user)
        await session.flush()
        user_id = user.id
        plain = await auth._issue_one_time_token(
            session, user_id, OneTimeTokenPurpose.VERIFY_EMAIL, now=T0
        )
        await session.commit()

    paused = asyncio.Event()

    async def verify() -> None:
        async with AsyncSession(engine) as session:
            original = session.execute
            first = True

            async def execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
                nonlocal first
                result = await original(statement, *args, **kwargs)
                text = str(statement)
                if first and ("FOR UPDATE" in text or text.startswith("UPDATE")):
                    first = False
                    paused.set()
                    await asyncio.sleep(0.5)
                return result

            session.execute = execute  # type: ignore[method-assign]
            await contract.verify_email(session, plain, now=T0)

    async def issuer() -> None:
        await paused.wait()
        await issue(engine, email, user_id)

    try:
        await _purge_throttle(engine, keys)
        await asyncio.wait_for(asyncio.gather(verify(), issuer()), 10)
        assert await _unused_tokens(engine, email) == 1
    finally:
        await _purge_user(engine, email, keys)
        await engine.dispose()


async def _purge_throttle(engine: AsyncEngine, keys: list[str]) -> None:
    async with AsyncSession(engine) as session:
        await session.execute(delete(AuthThrottle).where(AuthThrottle.key.in_(keys)))
        await session.commit()


async def test_verify_racing_token_issuer_does_not_deadlock() -> None:
    async def issue(engine: AsyncEngine, email: str, user_id: UUID) -> None:
        del email
        async with AsyncSession(engine) as session:
            await auth._issue_one_time_token(
                session, user_id, OneTimeTokenPurpose.VERIFY_EMAIL, now=T0
            )
            await session.commit()

    await _race_verify_against_issuer(issue)


async def test_verify_racing_register_resend_does_not_deadlock() -> None:
    async def issue(engine: AsyncEngine, email: str, user_id: UUID) -> None:
        del user_id
        async with AsyncSession(engine) as session:
            await register_and_deliver(
                session, FakeMailer(), _register_data(email), _meta(_RACE_IP), SETTINGS, now=T0
            )

    await _race_verify_against_issuer(issue)


async def test_parallel_registrations_from_one_ip_send_exactly_10_emails() -> None:
    engine = create_async_engine(str(SETTINGS.database_url), poolclass=NullPool)
    ip = "10.78.0.1"
    throttle = throttle_key("register-ip", ip)
    emails = [f"{uuid4()}@mail.com" for _ in range(12)]
    mailer = FakeMailer()

    async def register_once(email: str) -> None:
        async with AsyncSession(engine) as session:
            await register_and_deliver(
                session, mailer, _register_data(email), _meta(ip), SETTINGS, now=T0
            )

    try:
        await asyncio.wait_for(asyncio.gather(*(register_once(e) for e in emails)), 30)

        assert len(mailer.sent) == 10
        async with AsyncSession(engine) as session:
            counted = (
                await session.execute(
                    select(AuthThrottle.failures).where(AuthThrottle.key == throttle)
                )
            ).scalar_one()
        assert counted == 10  # over-limit attempts roll back: the counter never passes the limit
    finally:
        for email in emails:
            await _purge_user(engine, email, [throttle])
        await engine.dispose()
