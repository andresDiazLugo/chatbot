"""Authentication flows: registration, email verification, login and sessions.

Business rules live here; ``contract.py`` delegates to these functions. Every public
function commits its own transaction and sends email only after the commit. A password,
a session token or a one-time token is never logged, recorded in an event or returned
again after it was issued.

``now`` is a keyword argument only so tests can fix the clock; callers omit it.
"""

import asyncio
import ipaddress
import logging
import math
import unicodedata
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.identity import emails
from app.modules.identity.contract import (
    MAX_USER_AGENT_LENGTH,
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
    SessionInfo,
    SessionNotFoundError,
    TooManyAttemptsError,
    UserInfo,
    UserStatus,
    is_valid_email,
    normalize_email,
)
from app.modules.identity.models import (
    AuthEvent,
    AuthOneTimeToken,
    AuthSession,
    User,
    UserPassword,
)
from app.modules.identity.passwords import (
    hash_password,
    needs_rehash,
    validate_password,
    verify_dummy,
    verify_password,
)
from app.modules.identity.throttle import (
    ThrottleScope,
    blocked_until,
    clear,
    policies,
    record_failure,
    throttle_key,
)
from app.modules.identity.tokens import hash_token, issue_token
from app.shared.mail import EmailMessage, Mailer, MailError
from app.shared.redaction import sanitize

logger = logging.getLogger(__name__)

SESSION_IDLE_LIFETIME = timedelta(days=14)
SESSION_ABSOLUTE_LIFETIME = timedelta(days=60)
LAST_SEEN_INTERVAL = timedelta(minutes=5)
_TOKEN_LIFETIMES = {
    OneTimeTokenPurpose.VERIFY_EMAIL: timedelta(hours=24),
    OneTimeTokenPurpose.RESET_PASSWORD: timedelta(minutes=30),
}
_UNKNOWN_IP = "unknown"
_MAX_LOGIN_PASSWORD_LENGTH = 1024  # bounds the hashing work for absurd inputs
_INVALID_CREDENTIALS = "Invalid email or password"


def _now() -> datetime:
    return datetime.now(UTC)


def canonical_ip(value: str | None) -> str | None:
    """The compressed form of an IP, so every spelling shares one throttle key; else None."""
    if value is None:
        return None
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.compressed


def _user_agent(meta: RequestMeta | None) -> str | None:
    if meta is None or meta.user_agent is None:
        return None
    return meta.user_agent[:MAX_USER_AGENT_LENGTH]


async def _record_event(
    session: AsyncSession,
    type_: AuthEventType,
    user_id: UUID | None,
    meta: RequestMeta | None,
    data: dict[str, JsonValue] | None,
) -> None:
    """Add an audit row. ``data`` always goes through ``sanitize``. Does not commit."""
    session.add(
        AuthEvent(
            user_id=user_id,
            type=type_,
            ip_address=canonical_ip(meta.ip_address) if meta is not None else None,
            user_agent=_user_agent(meta),
            data=sanitize(data or {}),
        )
    )
    await session.flush()


async def _issue_one_time_token(
    session: AsyncSession,
    user_id: UUID,
    purpose: OneTimeTokenPurpose,
    *,
    now: datetime | None = None,
) -> str:
    """Supersede the user's earlier unused tokens of ``purpose`` and return a new plain one.

    The user row is locked until the caller's transaction ends, so concurrent issuers for
    one user run one after another and exactly one token stays unused.

    Lock order, for every code path that touches both ``users`` and ``auth_one_time_tokens``
    in one transaction (verify email, and the reset-password flow to come): lock the user
    row first (``SELECT ... FOR UPDATE``), then touch token rows. Taking a token row first
    and the user second deadlocks against this function.
    """
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())
    moment = now or _now()  # after the lock, so the surviving token has the latest expiry
    await session.execute(
        update(AuthOneTimeToken)
        .where(
            AuthOneTimeToken.user_id == user_id,
            AuthOneTimeToken.purpose == purpose,
            AuthOneTimeToken.used_at.is_(None),
        )
        .values(used_at=moment)
    )
    issued = issue_token("mht_")
    session.add(
        AuthOneTimeToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=issued.hashed,
            expires_at=moment + _TOKEN_LIFETIMES[purpose],
        )
    )
    await session.flush()
    return issued.plain


def _link(settings: Settings, page: str, token: str | None = None) -> str:
    link = f"{str(settings.public_web_url).rstrip('/')}/{page}"
    return f"{link}#token={token}" if token else link


async def _deliver(
    session: AsyncSession,
    mailer: Mailer,
    message: EmailMessage,
    user_id: UUID | None,
    meta: RequestMeta | None,
    kind: str,
) -> None:
    """Send after the commit. A failure never changes the caller's answer."""
    if not is_valid_email(message.to):
        logger.warning("Email not sent: invalid recipient", extra={"kind": kind})
        return
    try:
        await mailer.send(message)
    except MailError:
        # The error text is not logged: it could echo the message with its token.
        logger.warning("Email delivery failed", extra={"kind": kind})
        await _record_event(session, AuthEventType.EMAIL_SEND_FAILED, user_id, meta, {"kind": kind})
        await session.commit()


async def _find_user(session: AsyncSession, email: str) -> User | None:
    return (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()


def _scope_key(scope: ThrottleScope, value: str | None) -> str:
    return throttle_key(scope, value or _UNKNOWN_IP)


async def _blocked(session: AsyncSession, keys: list[str], now: datetime) -> datetime | None:
    """The latest ``blocked_until`` among ``keys``, checked before anything is recorded."""
    untils = [until for key in keys if (until := await blocked_until(session, key, now))]
    return max(untils) if untils else None


def _to_info(user: User) -> UserInfo:
    return UserInfo(
        id=user.id, display_name=user.display_name, email=user.email, status=user.status
    )


# ------------------------------------------------------------------ registration


async def register(
    session: AsyncSession,
    mailer: Mailer,
    data: Register,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> None:
    """Always looks the same from outside: three cases, one answer (nothing)."""
    moment = now or _now()
    email = normalize_email(data.email)
    password = validate_password(data.password, email)  # before any lookup: no enumeration
    password_hash = await asyncio.to_thread(hash_password, password)  # same cost in every case

    ip = canonical_ip(meta.ip_address)
    key = _scope_key("register-ip", ip)
    if await blocked_until(session, key, moment) is not None:
        await session.rollback()
        return
    await record_failure(session, key, policies(settings)["register-ip"], moment)

    user = await _find_user(session, email)
    message: EmailMessage
    if user is None:
        try:
            async with session.begin_nested():
                user = User(
                    display_name=data.display_name,
                    email=email,
                    locale=data.locale,
                    timezone=data.timezone,
                    status=UserStatus.ACTIVE,
                )
                session.add(user)
                await session.flush()
                session.add(UserPassword(user_id=user.id, password_hash=password_hash))
                await session.flush()
        except IntegrityError:  # a concurrent registration of the same email won
            user = await _find_user(session, email)
            if user is None:
                raise
        else:
            await _record_event(session, AuthEventType.REGISTERED, user.id, meta, {})
    if user.email_verified_at is None:
        token = await _issue_one_time_token(
            session, user.id, OneTimeTokenPurpose.VERIFY_EMAIL, now=moment
        )
        message = emails.verification_email(email, _link(settings, "verify-email", token))
        kind = "verify_email"
    else:
        message = emails.already_registered_email(email, _link(settings, "forgot-password"))
        kind = "already_registered"
    user_id = user.id
    await session.commit()
    await _deliver(session, mailer, message, user_id, meta, kind)


async def verify_email(session: AsyncSession, token: str, *, now: datetime | None = None) -> None:
    moment = now or _now()
    # Lock order: user row first (see ``_issue_one_time_token``). The unlocked lookup only
    # finds whose token this is; the conditional update below decides if it is still valid.
    user_id = (
        await session.execute(
            select(AuthOneTimeToken.user_id).where(
                AuthOneTimeToken.token_hash == hash_token(token),
                AuthOneTimeToken.purpose == OneTimeTokenPurpose.VERIFY_EMAIL,
            )
        )
    ).scalar_one_or_none()
    if user_id is None:
        await session.rollback()
        raise InvalidOrExpiredTokenError("The link is invalid or has expired")
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())
    used = (
        await session.execute(
            update(AuthOneTimeToken)
            .where(
                AuthOneTimeToken.token_hash == hash_token(token),
                AuthOneTimeToken.purpose == OneTimeTokenPurpose.VERIFY_EMAIL,
                AuthOneTimeToken.used_at.is_(None),
                AuthOneTimeToken.expires_at > moment,
            )
            .values(used_at=moment)
            .returning(AuthOneTimeToken.id)
        )
    ).scalar_one_or_none()
    if used is None:
        await session.rollback()
        raise InvalidOrExpiredTokenError("The link is invalid or has expired")
    await session.execute(
        update(User)
        .where(User.id == user_id, User.email_verified_at.is_(None))
        .values(email_verified_at=moment)
    )
    await _record_event(session, AuthEventType.EMAIL_VERIFIED, user_id, None, {})
    await session.commit()


# ------------------------------------------------------------------------- login


async def login(
    session: AsyncSession,
    mailer: Mailer,
    email: str,
    password: str,
    client: SessionClient,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> LoginResult:
    moment = now or _now()
    normalized = normalize_email(email)
    ip = canonical_ip(meta.ip_address)
    account_key = throttle_key("login-account", normalized)
    ip_key = _scope_key("login-ip", ip)

    # 1. Blocked? Answer before looking at the credentials or recording anything.
    until = await _blocked(session, [account_key, ip_key], moment)
    if until is not None:
        await _record_event(session, AuthEventType.LOGIN_THROTTLED, None, meta, {})
        await session.commit()
        retry_after = max(1, math.ceil((until - moment).total_seconds()))
        raise TooManyAttemptsError("Too many attempts. Try again later.", retry_after)

    # 2. Verify against the real hash, or a dummy one, so the time does not tell.
    candidate = unicodedata.normalize("NFKC", password[:_MAX_LOGIN_PASSWORD_LENGTH])
    row = (
        await session.execute(
            select(User, UserPassword.password_hash)
            .outerjoin(UserPassword, UserPassword.user_id == User.id)
            .where(User.email == normalized)
        )
    ).one_or_none()
    user = row[0] if row is not None else None
    stored_hash = row[1] if row is not None else None
    password_ok = False
    if user is None or stored_hash is None:
        await asyncio.to_thread(verify_dummy, candidate)
    else:
        password_ok = await asyncio.to_thread(verify_password, stored_hash, candidate)

    # 3 and 5. Wrong password, unknown email and suspended user fail identically.
    if user is None or stored_hash is None or not password_ok or user.status != UserStatus.ACTIVE:
        await record_failure(session, account_key, policies(settings)["login-account"], moment)
        await record_failure(session, ip_key, policies(settings)["login-ip"], moment)
        await _record_event(
            session, AuthEventType.LOGIN_FAILED, user.id if user is not None else None, meta, {}
        )
        await session.commit()
        raise InvalidCredentialsError(_INVALID_CREDENTIALS)

    # 4. Right password, email not verified: only now does the caller learn it.
    if user.email_verified_at is None:
        message = await _resend_verification(session, user, meta, settings, ip, moment)
        user_id = user.id
        await session.commit()
        if message is not None:
            await _deliver(session, mailer, message, user_id, meta, "verify_email")
        raise EmailNotVerifiedError("Verify your email before logging in")

    # 6. Success.
    await clear(session, account_key)
    if needs_rehash(stored_hash):  # only after a successful verify
        new_hash = await asyncio.to_thread(hash_password, candidate)
        await session.execute(
            update(UserPassword)
            .where(UserPassword.user_id == user.id)
            .values(password_hash=new_hash)
        )
    issued = issue_token("mhs_")
    expires_at = moment + SESSION_ABSOLUTE_LIFETIME
    auth_session = AuthSession(
        id=uuid4(),
        user_id=user.id,
        token_hash=issued.hashed,
        client=client,
        user_agent=_user_agent(meta),
        ip_address=ip,
        created_at=moment,
        last_seen_at=moment,
        expires_at=expires_at,
    )
    session.add(auth_session)
    await session.flush()
    await _record_event(
        session, AuthEventType.LOGIN_SUCCEEDED, user.id, meta, {"client": client.value}
    )
    result = LoginResult(
        user=_to_info(user),
        session_id=auth_session.id,
        session_token=issued.plain,
        expires_at=expires_at,
    )
    await session.commit()
    return result


async def _resend_verification(
    session: AsyncSession,
    user: User,
    meta: RequestMeta,
    settings: Settings,
    ip: str | None,
    now: datetime,
) -> EmailMessage | None:
    """A new verification email, unless the resend throttle (``register-ip``) says no."""
    if user.email is None:
        return None
    key = _scope_key("register-ip", ip)
    if await blocked_until(session, key, now) is not None:
        return None
    await record_failure(session, key, policies(settings)["register-ip"], now)
    token = await _issue_one_time_token(session, user.id, OneTimeTokenPurpose.VERIFY_EMAIL, now=now)
    return emails.verification_email(user.email, _link(settings, "verify-email", token))


# --------------------------------------------------------------------- sessions


def _active(now: datetime) -> list[ColumnElement[bool]]:
    return [
        AuthSession.revoked_at.is_(None),
        AuthSession.expires_at > now,
        AuthSession.last_seen_at > now - SESSION_IDLE_LIFETIME,
    ]


async def authenticate(
    session: AsyncSession, token: str, settings: Settings, *, now: datetime | None = None
) -> AuthenticatedUser | None:
    """The user behind a session token, or None. Lifetimes are fixed (not settings)."""
    del settings
    moment = now or _now()
    if not token.startswith("mhs_"):
        return None
    row = (
        await session.execute(
            select(AuthSession.id, AuthSession.user_id, AuthSession.last_seen_at)
            .join(User, User.id == AuthSession.user_id)
            .where(
                AuthSession.token_hash == hash_token(token),
                User.status == UserStatus.ACTIVE,
                *_active(moment),
            )
        )
    ).one_or_none()
    if row is None:
        return None
    if moment - row.last_seen_at >= LAST_SEEN_INTERVAL:
        await session.execute(
            update(AuthSession).where(AuthSession.id == row.id).values(last_seen_at=moment)
        )
        await session.commit()
    return AuthenticatedUser(user_id=row.user_id, session_id=row.id)


async def logout(
    session: AsyncSession,
    auth: AuthenticatedUser,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> None:
    moment = now or _now()
    await session.execute(
        update(AuthSession)
        .where(AuthSession.id == auth.session_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=moment, revoked_reason="logout")
    )
    await _record_event(session, AuthEventType.LOGGED_OUT, auth.user_id, meta, {})
    await session.commit()


async def list_sessions(
    session: AsyncSession, auth: AuthenticatedUser, *, now: datetime | None = None
) -> list[SessionInfo]:
    moment = now or _now()
    rows = (
        await session.execute(
            select(AuthSession)
            .where(AuthSession.user_id == auth.user_id, *_active(moment))
            .order_by(AuthSession.created_at.desc(), AuthSession.id)
        )
    ).scalars()
    return [
        SessionInfo(
            id=row.id,
            client=row.client,
            user_agent=row.user_agent,
            ip_address=str(row.ip_address) if row.ip_address is not None else None,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            current=row.id == auth.session_id,
        )
        for row in rows
    ]


async def revoke_session(
    session: AsyncSession,
    auth: AuthenticatedUser,
    session_id: UUID,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> None:
    """Revoke one of the user's own sessions; any other id is "not found", never "forbidden"."""
    moment = now or _now()
    result = await session.execute(
        update(AuthSession)
        .where(
            AuthSession.id == session_id,
            AuthSession.user_id == auth.user_id,
            AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=moment, revoked_reason="revoked_by_user")
        .returning(AuthSession.id)
    )
    if result.scalar_one_or_none() is None:
        await session.rollback()
        raise SessionNotFoundError("Session not found")
    await _record_event(
        session, AuthEventType.SESSION_REVOKED, auth.user_id, meta, {"session_id": str(session_id)}
    )
    await session.commit()


async def revoke_other_sessions(
    session: AsyncSession,
    auth: AuthenticatedUser,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> int:
    moment = now or _now()
    result = await session.execute(
        update(AuthSession)
        .where(
            AuthSession.user_id == auth.user_id,
            AuthSession.id != auth.session_id,
            AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=moment, revoked_reason="revoked_others")
        .returning(AuthSession.id)
    )
    count = len(result.all())
    if count:
        await _record_event(
            session, AuthEventType.SESSION_REVOKED, auth.user_id, meta, {"count": count}
        )
    await session.commit()
    return count


async def suspend_user(
    session: AsyncSession, user_id: UUID, *, now: datetime | None = None
) -> None:
    """Suspend a user and revoke every session. An unknown id changes nothing."""
    moment = now or _now()
    await session.execute(
        update(User).where(User.id == user_id).values(status=UserStatus.SUSPENDED)
    )
    result = await session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=moment, revoked_reason="user_suspended")
        .returning(AuthSession.id)
    )
    count = len(result.all())
    if count:
        await _record_event(session, AuthEventType.SESSION_REVOKED, user_id, None, {"count": count})
    await session.commit()
