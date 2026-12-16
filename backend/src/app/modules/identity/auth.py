"""Authentication flows: registration, email verification, login and sessions.

Business rules live here; ``contract.py`` delegates to these functions. Every public
function commits its own transaction and sends email only after the commit. A password,
a session token or a one-time token is never logged, recorded in an event or returned
again after it was issued.

``now`` is a keyword argument only so tests can fix the clock; callers omit it.

Lock order. Every transaction that takes more than one of these locks takes them in this
order, never backwards:

1. ``auth_throttles`` rows (``record_failure`` / ``clear``);
2. the ``users`` row, ``SELECT ... FOR UPDATE`` through ``_lock_user``;
3. ``user_passwords`` rows (updates only, always after the user lock: the row has a foreign
   key to ``users``, and a transaction that updated it first would then need ``KEY SHARE``
   on a user row that ``reset_password`` / ``change_password`` hold ``FOR UPDATE`` while they
   wait for this one: a deadlock);
4. ``auth_one_time_tokens`` rows;
5. ``auth_sessions`` rows;
6. ``auth_events`` (inserts only; the foreign key takes ``KEY SHARE`` on ``users``, which
   the transaction's own ``FOR UPDATE`` already covers).

So every path that revokes sessions (``logout``, ``revoke_session``,
``revoke_other_sessions``, ``suspend_user``, ``reset_password``, ``change_password``) locks
the user row before it touches a session row, and every token path (``verify_email``,
``reset_password``, ``_issue_one_time_token``) locks the user before the token rows. A path
that locked sessions first would deadlock with these: its event insert needs ``KEY SHARE``
on a user row that another transaction holds ``FOR UPDATE`` while waiting for the sessions.
Slow work (Argon2) happens before the user lock is taken, never while holding it.

``login`` verifies the password without any lock, so a reset or change can finish in
between. Its success path therefore locks the user, re-reads the stored hash and the status,
and goes on only if the hash is still the one it verified and the user is still active.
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
from sqlalchemy.dialects.postgresql import insert as pg_insert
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
    PendingEmail,
    Register,
    RequestMeta,
    SessionClient,
    SessionInfo,
    SessionNotFoundError,
    TooManyAttemptsError,
    UserInfo,
    UserNotFoundError,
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
    WeakPasswordError,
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
    record_attempt,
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


async def _lock_user(session: AsyncSession, user_id: UUID) -> UserStatus | None:
    """Lock the user row until the transaction ends; its status as of the lock, or None."""
    return (
        await session.execute(select(User.status).where(User.id == user_id).with_for_update())
    ).scalar_one_or_none()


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

    Lock order: see the module docstring. Every path that touches both ``users`` and
    ``auth_one_time_tokens`` locks the user row first, then the token rows. Taking a token
    row first and the user second deadlocks against this function.
    """
    await _lock_user(session, user_id)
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


async def deliver_email(
    session: AsyncSession, mailer: Mailer, pending: PendingEmail, meta: RequestMeta | None
) -> None:
    await _deliver(session, mailer, pending.message, pending.user_id, meta, pending.kind)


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
    data: Register,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> PendingEmail | None:
    """Always looks the same from outside: three cases, one answer (nothing)."""
    moment = now or _now()
    email = normalize_email(data.email)
    password = validate_password(data.password, email)  # before any lookup: no enumeration
    password_hash = await asyncio.to_thread(hash_password, password)  # same cost in every case

    ip = canonical_ip(meta.ip_address)
    key = _scope_key("register-ip", ip)
    if await blocked_until(session, key, moment) is not None:  # fast path
        await session.rollback()
        return None
    # Record first, then act only if this attempt is within the limit: the returned count is
    # atomic, so parallel requests cannot all pass a check made before any of them recorded.
    policy = policies(settings)["register-ip"]
    if await record_attempt(session, key, policy, moment) > policy.max_failures:
        await session.rollback()
        return None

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
    return PendingEmail(message, user_id, kind)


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
    await _lock_user(session, user_id)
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
    new_hash: str | None = None
    if needs_rehash(stored_hash):  # only after a successful verify
        new_hash = await asyncio.to_thread(hash_password, candidate)  # before the user lock
    await clear(session, account_key)  # throttle row first, then the user (module docstring)
    # The password was verified without a lock. A reset or change may have won since: continue
    # only if the user is still active and the hash is still the one we verified.
    status = await _lock_user(session, user.id)
    current_hash = (
        await session.execute(
            select(UserPassword.password_hash).where(UserPassword.user_id == user.id)
        )
    ).scalar_one_or_none()
    if status != UserStatus.ACTIVE or current_hash != stored_hash:
        await session.rollback()
        raise InvalidCredentialsError(_INVALID_CREDENTIALS)
    if new_hash is not None:  # compare-and-set on the verified hash
        rehashed = (
            await session.execute(
                update(UserPassword)
                .where(UserPassword.user_id == user.id, UserPassword.password_hash == stored_hash)
                .values(password_hash=new_hash)
                .returning(UserPassword.user_id)
            )
        ).scalar_one_or_none()
        if rehashed is None:
            await session.rollback()
            raise InvalidCredentialsError(_INVALID_CREDENTIALS)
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
    if await blocked_until(session, key, now) is not None:  # fast path
        return None
    policy = policies(settings)["register-ip"]
    if await record_attempt(session, key, policy, now) > policy.max_failures:
        return None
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
    await _lock_user(session, auth.user_id)  # user before sessions (module docstring)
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
    await _lock_user(session, auth.user_id)  # user before sessions (module docstring)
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
    await _lock_user(session, auth.user_id)  # user before sessions (module docstring)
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
    await _lock_user(session, user_id)  # user before sessions (module docstring)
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


# -------------------------------------------------------------- password reset


async def forgot_password(
    session: AsyncSession,
    email: str,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> PendingEmail | None:
    """Email a reset link to an active account. Silent in every other case.

    Returns the email to send, or ``None``. The caller sends it after answering, so the
    response takes the same time whether or not the account exists.

    An unknown email, a suspended user and a throttled request all look the same from
    outside: nothing is raised and nothing is sent. The throttles are counted atomically
    and the email goes only if the count is within the limit, so exactly 3 requests per
    account and 10 per IP get through each hour, however they interleave.
    An unverified user gets the email too: receiving it proves the address.
    """
    moment = now or _now()
    normalized = normalize_email(email)
    ip_key = _scope_key("forgot-ip", canonical_ip(meta.ip_address))
    account_key = throttle_key("forgot-account", normalized)

    if await _blocked(session, [ip_key, account_key], moment) is not None:  # fast path
        await session.rollback()
        return None
    # Counted for every email, known or not, so the throttle reveals nothing. Record first and
    # act only if both counts are within the limits: the counts are atomic, so parallel
    # requests cannot all pass a check made before any of them recorded. An over-limit
    # request rolls back, so the counters never go past the limit.
    ip_policy = policies(settings)["forgot-ip"]
    account_policy = policies(settings)["forgot-account"]
    ip_count = await record_attempt(session, ip_key, ip_policy, moment)
    account_count = await record_attempt(session, account_key, account_policy, moment)
    if ip_count > ip_policy.max_failures or account_count > account_policy.max_failures:
        await session.rollback()
        return None

    user = await _find_user(session, normalized)
    if user is None or user.email is None or user.status != UserStatus.ACTIVE:
        await session.commit()  # keeps the throttle counts
        return None
    token = await _issue_one_time_token(
        session, user.id, OneTimeTokenPurpose.RESET_PASSWORD, now=moment
    )
    message = emails.reset_email(user.email, _link(settings, "reset-password", token))
    user_id = user.id
    await _record_event(session, AuthEventType.PASSWORD_RESET_REQUESTED, user_id, meta, {})
    await session.commit()
    return PendingEmail(message, user_id, "reset_password")


async def reset_password(
    session: AsyncSession,
    token: str,
    new_password: str,
    meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> None:
    """Set a new password with a reset token; revoke every session; verify the email."""
    moment = now or _now()
    token_hash = hash_token(token)
    # Lock order (module docstring): the lookup is unlocked; it only finds whose token this
    # is. The user row is locked next, and the conditional token update below decides.
    row = (
        await session.execute(
            select(AuthOneTimeToken.user_id, User.email)
            .join(User, User.id == AuthOneTimeToken.user_id)
            .where(
                AuthOneTimeToken.token_hash == token_hash,
                AuthOneTimeToken.purpose == OneTimeTokenPurpose.RESET_PASSWORD,
                AuthOneTimeToken.used_at.is_(None),
                AuthOneTimeToken.expires_at > moment,
            )
        )
    ).one_or_none()
    if row is None:
        await session.rollback()
        raise InvalidOrExpiredTokenError("The link is invalid or has expired")
    user_id = row.user_id
    try:
        password = validate_password(new_password, row.email)
    except WeakPasswordError:
        await session.rollback()  # the token stays usable
        raise
    new_hash = await asyncio.to_thread(hash_password, password)  # before the lock

    status = await _lock_user(session, user_id)
    used = None
    if status == UserStatus.ACTIVE:
        used = (
            await session.execute(
                update(AuthOneTimeToken)
                .where(
                    AuthOneTimeToken.token_hash == token_hash,
                    AuthOneTimeToken.purpose == OneTimeTokenPurpose.RESET_PASSWORD,
                    AuthOneTimeToken.used_at.is_(None),
                    AuthOneTimeToken.expires_at > moment,
                )
                .values(used_at=moment)
                .returning(AuthOneTimeToken.id)
            )
        ).scalar_one_or_none()
    if used is None:  # used or superseded since the lookup, or the user got suspended
        await session.rollback()
        raise InvalidOrExpiredTokenError("The link is invalid or has expired")
    await _set_password(session, user_id, new_hash, moment)
    await session.execute(
        update(User)
        .where(User.id == user_id, User.email_verified_at.is_(None))
        .values(email_verified_at=moment)
    )
    revoked = await _revoke_sessions(session, user_id, moment, "password_reset")
    await _record_event(
        session, AuthEventType.PASSWORD_RESET, user_id, meta, {"sessions_revoked": revoked}
    )
    await session.commit()


async def set_password_as_admin(
    session: AsyncSession, email: str, new_password: str, *, now: datetime | None = None
) -> None:
    """Set a password without a token (``set-password`` command); verify the email; revoke all.

    Same lock order as ``reset_password``: hash first, then the user row, then the rest.
    """
    moment = now or _now()
    normalized = normalize_email(email)
    shown = email.strip()[:100]  # never echo a huge argument
    # An address that could not be stored (NUL, invalid UTF-8, too long) cannot be a user.
    user = await _find_user(session, normalized) if is_valid_email(normalized) else None
    if user is None:
        await session.rollback()
        raise UserNotFoundError(f"No user with email {shown}")
    user_id = user.id
    try:
        password = validate_password(new_password, normalized)
    except WeakPasswordError:
        await session.rollback()
        raise
    new_hash = await asyncio.to_thread(hash_password, password)  # before the lock

    if await _lock_user(session, user_id) is None:  # deleted since the lookup
        await session.rollback()
        raise UserNotFoundError(f"No user with email {shown}")
    await _set_password(session, user_id, new_hash, moment)
    await session.execute(
        update(User)
        .where(User.id == user_id, User.email_verified_at.is_(None))
        .values(email_verified_at=moment)
    )
    revoked = await _revoke_sessions(session, user_id, moment, "password_set_by_cli")
    await _record_event(
        session,
        AuthEventType.PASSWORD_CHANGED,
        user_id,
        None,
        {"via": "cli", "sessions_revoked": revoked},
    )
    await session.commit()


async def change_password(
    session: AsyncSession,
    auth: AuthenticatedUser,
    current_password: str,
    new_password: str,
    meta: RequestMeta,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> None:
    """Change the password of a logged-in user; revoke every other session.

    A wrong current password counts on the ``login-account`` throttle, like a failed login,
    and a blocked account is refused before the password is looked at.
    """
    moment = now or _now()
    row = (
        await session.execute(
            select(User.email, User.status, UserPassword.password_hash)
            .outerjoin(UserPassword, UserPassword.user_id == User.id)
            .where(User.id == auth.user_id)
        )
    ).one_or_none()
    if (
        row is None
        or row.email is None
        or row.password_hash is None
        or row.status != UserStatus.ACTIVE
    ):
        await session.rollback()
        raise InvalidCredentialsError(_INVALID_CREDENTIALS)
    account_key = throttle_key("login-account", row.email)

    until = await blocked_until(session, account_key, moment)
    if until is not None:
        await _record_event(session, AuthEventType.LOGIN_THROTTLED, auth.user_id, meta, {})
        await session.commit()
        retry_after = max(1, math.ceil((until - moment).total_seconds()))
        raise TooManyAttemptsError("Too many attempts. Try again later.", retry_after)

    candidate = unicodedata.normalize("NFKC", current_password[:_MAX_LOGIN_PASSWORD_LENGTH])
    if not await asyncio.to_thread(verify_password, row.password_hash, candidate):
        await record_failure(session, account_key, policies(settings)["login-account"], moment)
        await _record_event(
            session, AuthEventType.LOGIN_FAILED, auth.user_id, meta, {"via": "change_password"}
        )
        await session.commit()
        raise InvalidCredentialsError(_INVALID_CREDENTIALS)

    try:
        password = validate_password(new_password, row.email)
    except WeakPasswordError:
        await session.rollback()  # nothing was consumed
        raise
    new_hash = await asyncio.to_thread(hash_password, password)  # before the lock

    status = await _lock_user(session, auth.user_id)
    # Compare-and-set on the hash we verified: a reset or another change that won the lock
    # first has made our verification stale.
    changed = None
    if status == UserStatus.ACTIVE:
        changed = (
            await session.execute(
                update(UserPassword)
                .where(
                    UserPassword.user_id == auth.user_id,
                    UserPassword.password_hash == row.password_hash,
                )
                .values(password_hash=new_hash, changed_at=moment)
                .returning(UserPassword.user_id)
            )
        ).scalar_one_or_none()
    if changed is None:
        await session.rollback()
        raise InvalidCredentialsError(_INVALID_CREDENTIALS)
    revoked = await _revoke_sessions(
        session, auth.user_id, moment, "password_changed", keep=auth.session_id
    )
    await _record_event(
        session, AuthEventType.PASSWORD_CHANGED, auth.user_id, meta, {"sessions_revoked": revoked}
    )
    await session.commit()


async def _set_password(
    session: AsyncSession, user_id: UUID, password_hash: str, moment: datetime
) -> None:
    """Store a password hash, creating the row for a user that had none."""
    insert = pg_insert(UserPassword).values(
        user_id=user_id, password_hash=password_hash, changed_at=moment
    )
    await session.execute(
        insert.on_conflict_do_update(
            index_elements=[UserPassword.user_id],
            set_={"password_hash": password_hash, "changed_at": moment},
        )
    )


async def _revoke_sessions(
    session: AsyncSession,
    user_id: UUID,
    moment: datetime,
    reason: str,
    *,
    keep: UUID | None = None,
) -> int:
    """Revoke the user's active sessions (except ``keep``); the caller holds the user lock."""
    conditions = [AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)]
    if keep is not None:
        conditions.append(AuthSession.id != keep)
    result = await session.execute(
        update(AuthSession)
        .where(*conditions)
        .values(revoked_at=moment, revoked_reason=reason)
        .returning(AuthSession.id)
    )
    return len(result.all())
