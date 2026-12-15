# Own Authentication Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Email and password login built into the backend, with revocable sessions, email verification, password reset, brute-force limits and an audit trail.

**Architecture:** All code lives in the existing `identity` module (`backend/src/app/modules/identity/`). Other modules reach it only through `contract.py`.
- **Sessions:** opaque random tokens, stored as SHA-256 in PostgreSQL. A FastAPI dependency resolves the token from a cookie or a bearer header.
- **Throttles:** PostgreSQL rows updated with one atomic upsert.
- **Email:** a `Mailer` protocol in `shared`, with an SMTP implementation; development uses Mailpit.

**Tech Stack:** Python 3.13, FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2, `argon2-cffi` (new), standard-library `smtplib`, pytest + httpx `ASGITransport`.

**Spec:** [docs/superpowers/specs/2026-12-15-own-authentication-design.md](../specs/2026-12-15-own-authentication-design.md). Read it in full before any task; this plan does not repeat its reasoning.

## Global Constraints

- Every command runs inside `backend/`. Each task passes `uv run ruff format . && uv run ruff check .`, `uv run mypy` (strict), `uv run pytest` and `uv run pytest -m integration` before its commit.
- Commits are Conventional Commits ending with a `Refs #<issue>` line, with no AI attribution. Tests and docs go in the same commit as the behavior.
- One new dependency only: `argon2-cffi`. No mail library, no Redis.
- Passwords: 12 to 128 characters after NFKC normalization; no composition rules; reject a password that contains the full email, or its local part when that has 4 or more characters, and common passwords.
- Argon2id with `argon2-cffi` `PasswordHasher()` defaults; rehash on login when `check_needs_rehash` is true.
- Tokens: `secrets.token_urlsafe(32)` with prefix `mhs_` (session) or `mht_` (one-time); store only SHA-256 hex.
- Session lifetime: 14 days idle, 60 days absolute; `last_seen_at` written at most every 5 minutes.
- One-time tokens: email verification valid 24 hours, password reset valid 30 minutes. Issuing one invalidates the user's earlier unused tokens of the same purpose.
- Throttles:
  - per account: 5 failures, then a block of 1 minute that doubles up to 1 hour; it resets on success or after 24 hours without failures (counted from the last failure);
  - per IP: 30 failures in 15 minutes block the IP for 15 minutes;
  - `register` and `forgot`: 10 per hour per IP; `forgot` also 3 per hour per account.
- Cookie:
  - `local` and `test`: `mh_session`, without `Secure`;
  - `staging` and `production`: `__Host-mh_session` with `Secure`;
  - always `HttpOnly`, `SameSite=Lax`, `Path=/`, no `Domain`, and `Max-Age` equal to the absolute lifetime.
- Never log, trace, audit or return (after issuing) a password, session token or one-time token. Tenant isolation rules are untouched: these tables are platform-level, not workspace-owned.
- `register` and `forgot` always answer `202` with the same body. Login failures always answer `401 invalid_credentials` with the same body.
- Each task's tests are written first and observed failing (RED) before the code.

## Review Focus

1. **Two concurrent failed logins on the same account.** The counter must count both. A lost update would let an attacker double the guess rate. Pinned in Task 3 (`test_concurrent_failures_are_both_counted`).
2. **Email with different case or spaces** (`" Ana@Mail.com "`): registration, login, forgot and `set-password` treat it as `ana@mail.com`. Pinned in Task 5 (`test_email_is_normalized_everywhere`).
3. **A reset token used twice, or after a newer one was issued.** Both are rejected. Pinned in Task 6 (`test_reset_token_is_single_use_and_superseded`).
4. **A request carrying both a cookie and a bearer token for different sessions** is rejected with `401`, not silently resolved to one of them. Pinned in Task 7 (`test_cookie_and_bearer_mismatch_is_rejected`).
5. **SMTP down during register or forgot:** the endpoint still answers `202`, the failure is logged without the token, and an `email_send_failed` event is recorded. Pinned in Task 5 (`test_mail_failure_does_not_change_the_answer`).

---

### Task 1: Tables and migration

**Files:**
- Modify: `src/app/modules/identity/models.py`, `src/app/modules/identity/contract.py`, `src/app/modules/identity/service.py` (normalize the email in `create_user`)
- Create: `migrations/versions/<rev>_add_authentication_tables.py`
- Test: `tests/modules/identity/test_models.py`

**Interfaces:**
- Produces:
  - **Enums in `identity/contract.py`:**
    - `SessionClient(StrEnum)`: `WEB`, `MOBILE`.
    - `OneTimeTokenPurpose(StrEnum)`: `VERIFY_EMAIL`, `RESET_PASSWORD`.
    - `AuthEventType(StrEnum)`: `REGISTERED`, `EMAIL_VERIFIED`, `LOGIN_SUCCEEDED`, `LOGIN_FAILED`, `LOGIN_THROTTLED`, `LOGGED_OUT`, `SESSION_REVOKED`, `PASSWORD_CHANGED`, `PASSWORD_RESET_REQUESTED`, `PASSWORD_RESET`, `EMAIL_SEND_FAILED`.
  - **Email helper:** `normalize_email(email: str) -> str` in `identity/contract.py`. It trims and lowercases.
  - **`User`:** gains `email_verified_at: Mapped[datetime | None]`.
  - **New models in `identity/models.py`:**
    - `UserPassword` (`user_passwords`): `user_id` (PK, FK to users, `ON DELETE CASCADE`), `password_hash`, `changed_at`.
    - `AuthSession` (`auth_sessions`): `id`, `user_id`, `token_hash` (unique), `client`, `user_agent` (max 255), `ip_address` (`INET`, nullable), `created_at`, `last_seen_at`, `expires_at`, `revoked_at` (nullable), `revoked_reason` (nullable). Index on `(user_id, revoked_at)`.
    - `AuthOneTimeToken` (`auth_one_time_tokens`): `id`, `user_id`, `purpose`, `token_hash` (unique), `expires_at`, `used_at` (nullable).
    - `AuthThrottle` (`auth_throttles`): `key` (PK, text), `failures` (int), `window_started_at`, `blocked_until` (nullable), `updated_at`.
    - `AuthEvent` (`auth_events`): `id`, `user_id` (nullable), `type`, `ip_address`, `user_agent`, `data` (JSONB), `created_at`. Index on `(user_id, created_at)`.

- [ ] **Step 1: Write the failing tests** (integration)

```python
async def test_create_user_stores_normalized_email(db_session): ...
    # create_user(email=" Ana@Mail.COM ") -> UserInfo.email == "ana@mail.com"
async def test_password_row_is_deleted_with_its_user(db_session): ...
async def test_session_token_hash_is_unique(db_session): ...
    # second AuthSession with same token_hash -> IntegrityError
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest -m integration tests/modules/identity/test_models.py -v`
Expected: FAIL (`ImportError` for the new models).

- [ ] **Step 3: Implement the models, `normalize_email`, and the migration**

Generate the migration with `uv run alembic revision --autogenerate -m "add authentication tables"`, then edit its `upgrade()` to do the following, in this order, before adding the tables:
1. Lowercase and trim the existing emails.
2. Stop if that would create duplicates, by raising `RuntimeError("Two users share the email <email> after lowercasing; resolve it by hand before migrating")`. Check with a `GROUP BY lower(trim(email)) HAVING count(*) > 1` query.
3. Add `email_verified_at`.

The existing unique constraint on `email` stays. `downgrade()` drops the new tables and the column; it does not restore the original case.

- [ ] **Step 4: Run the migration and the tests**

Run: `uv run alembic upgrade head && uv run alembic downgrade -1 && uv run alembic upgrade head && uv run alembic check && uv run pytest -m integration tests/modules/identity -v`
Expected: upgrade, then downgrade, then upgrade without errors; `alembic check` reports "No new upgrade operations detected"; the tests pass.

- [ ] **Step 5: Check that a collision stops the migration**

Run it by hand on a throwaway database:
1. Create it with `createdb` through `docker compose exec postgres`.
2. Migrate it to the previous revision.
3. Insert two users, `a@x.com` and `A@x.com`.
4. Upgrade.

Expected: the upgrade fails with the `RuntimeError` message above. Drop the database afterwards.

- [ ] **Step 6: Commit** — `feat(identity): add authentication tables`

---

### Task 2: Password and token primitives

**Files:**
- Create: `src/app/modules/identity/passwords.py`, `src/app/modules/identity/tokens.py`, and `src/app/modules/identity/data/common_passwords.txt`, a published list of about 10,000 passwords of 12 to 128 characters. Record its source and license in a header comment, or in a `README` next to it if the format does not allow comments.
- Modify: `pyproject.toml` (`uv add argon2-cffi`)
- Test: `tests/modules/identity/test_passwords.py`, `tests/modules/identity/test_tokens.py`

**Interfaces:**
- Produces, in `passwords.py`:
  - `class WeakPasswordError(AppError)`, with `code = "weak_password"`.
  - `validate_password(password: str, email: str | None) -> str`. It returns the NFKC-normalized password, or raises `WeakPasswordError` with one of these messages:
    - `"Password must be at least 12 characters"`;
    - `"Password must be at most 128 characters"`;
    - `"Password must not contain your email"`;
    - `"Password is too common"`.
  - `hash_password(password: str) -> str`, `verify_password(password_hash: str, password: str) -> bool` (never raises on a mismatch), `needs_rehash(password_hash: str) -> bool`.
  - `verify_dummy(password: str) -> None`. It verifies against a module-level hash computed once, at import.
- Produces, in `tokens.py`:
  - `class IssuedToken(NamedTuple)`, with fields `plain: str` and `hashed: str`.
  - `issue_token(prefix: Literal["mhs_", "mht_"]) -> IssuedToken`.
  - `hash_token(plain: str) -> str`, which returns SHA-256 hex.

- [ ] **Step 1: Write the failing tests** (unit)

```python
def test_rejects_11_chars_accepts_12(): ...
def test_counts_length_after_nfkc():  # "ﬁ" (1 char) normalizes to "fi" (2 chars)
def test_rejects_129_chars(): ...
def test_rejects_email_and_local_part():  # email "ana.perez@mail.com", password "xxana.perezxx"
def test_rejects_common_password_case_insensitively():  # "Password123456" if listed; use an entry from the file
def test_hash_verifies_and_wrong_password_does_not(): ...
def test_hash_is_argon2id():  # hash_password("x"*12).startswith("$argon2id$")
def test_verify_dummy_runs_a_real_verification(monkeypatch):  # spy on PasswordHasher.verify: called once
def test_issued_token_has_prefix_and_its_hash_matches(): ...
def test_two_issued_tokens_differ(): ...
```

- [ ] **Step 2: Run them to see them fail** — `uv run pytest tests/modules/identity/test_passwords.py tests/modules/identity/test_tokens.py -v`. Expected: `ModuleNotFoundError`.
- [ ] **Step 3: Implement both modules.** Load the common-password list once into a `frozenset` of lowercased entries, with `importlib.resources`.
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(identity): add password rules, hashing and tokens`

---

### Task 3: Throttles

**Files:**
- Create: `src/app/modules/identity/throttle.py`
- Modify: `src/app/config.py` (throttle settings)
- Test: `tests/modules/identity/test_throttle.py`

**Interfaces:**
- Produces:
  - `ThrottlePolicy`, a frozen dataclass, with fields:
    - `max_failures: int`, `window: timedelta`, `block: timedelta`;
    - `doubling: bool`, `max_block: timedelta`, `sliding: bool`, `until_window_end: bool`.
  - `policies(settings: Settings) -> dict[ThrottleScope, ThrottlePolicy]`, where `ThrottleScope = Literal["login-account", "login-ip", "register-ip", "forgot-ip", "forgot-account"]`.
  - `throttle_key(scope: ThrottleScope, value: str) -> str`. For scopes ending in `-account`, the value is SHA-256 hex of the normalized email.
  - `async blocked_until(session, key: str, now: datetime) -> datetime | None`.
  - `async record_failure(session, key: str, policy: ThrottlePolicy, now: datetime) -> datetime | None`. It returns the new `blocked_until`, if any. It is one `INSERT ... ON CONFLICT (key) DO UPDATE ... RETURNING`, so concurrent calls never lose a count.
  - `async clear(session, key: str) -> None`.
- **Settings**, with the defaults taken from Global Constraints:
  - `auth_login_account_max_failures=5`, `auth_login_account_block_seconds=60`, `auth_login_account_max_block_seconds=3600`;
  - `auth_login_ip_max_failures=30`, `auth_login_ip_window_seconds=900`, `auth_login_ip_block_seconds=900`;
  - `auth_register_ip_per_hour=10`, `auth_forgot_ip_per_hour=10`, `auth_forgot_account_per_hour=3`.
- **Counting rule:** the window restarts when `now - window_started_at > window`. With `sliding` (the account policy, window 24 hours) it restarts when `now - updated_at > window`, that is, 24 hours after the last failure.
  - **Doubling** (account): once failures reach the maximum, the block is `block * 2 ** (failures - max_failures)`, capped at `max_block`.
  - **Not doubling** (IP and the per-hour limits): when the count in the window reaches the maximum, the block is `block`, or, with `until_window_end` (the per-hour limits), until the window ends.

- [ ] **Step 1: Write the failing tests** (integration; pass explicit `now` values)

```python
async def test_account_blocks_after_5_failures_for_1_minute(db_session): ...
async def test_account_block_doubles_and_caps_at_1_hour(db_session):  # failures 6,7,...: 2m,4m,...,60m,60m
async def test_account_counter_resets_after_24h_quiet(db_session): ...
async def test_ip_blocks_at_30_failures_in_15_minutes_not_31_in_16(db_session): ...
async def test_clear_removes_the_block(db_session): ...
async def test_concurrent_failures_are_both_counted():  # two separate sessions/connections, asyncio.gather, then failures == 2; clean up the key
async def test_account_key_does_not_contain_the_email(): ...
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement** `throttle.py` and the settings.
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(identity): add brute-force throttles`

---

### Task 4: Mail

**Files:**
- Create: `src/app/shared/mail.py`, `src/app/modules/identity/emails.py`, `tests/fakes/mailer.py`
- Modify:
  - `src/app/config.py`;
  - `docker-compose.yml` (repository root): add a `mailpit` service, image `axllent/mailpit`, ports `1025:1025` and `8025:8025`;
  - `src/app/setup.py`: the env template keys, and a Mailpit check (left to the builder) that reports `✓ Mailpit answers` or a hint to start it.
- Test: `tests/shared/test_mail.py`, `tests/modules/identity/test_emails.py`, `tests/test_setup.py` (new cases)

**Interfaces:**
- Produces:
  - **`shared/mail.py`:**
    - `class EmailMessage(Contract)`, with fields `to: str`, `subject: str`, `text: str`, `html: str`.
    - `class Mailer(Protocol)`, with `async def send(self, message: EmailMessage) -> None`. It raises `MailError(AppError)`, with `code = "mail_failed"`.
    - `class SmtpMailer`, built with `SmtpMailer(settings: Settings)`. It runs `smtplib` in `asyncio.to_thread`, uses STARTTLS when `smtp_starttls`, and logs in when a username is set.
    - `get_mailer() -> Mailer`, a FastAPI dependency that returns `SmtpMailer(get_settings())`.
  - **`tests/fakes/mailer.py`:** `class FakeMailer`, with `sent: list[EmailMessage]`, a `fail: bool` flag, and `def last_token(self) -> str`, which extracts the token after `#token=` from the last message.
  - **`identity/emails.py`:**
    - `verification_email(to: str, link: str) -> EmailMessage`;
    - `reset_email(to: str, link: str) -> EmailMessage`;
    - `already_registered_email(to: str, reset_link: str) -> EmailMessage`.

    The texts are short and in Spanish (left to the builder).
- **Settings:**
  - `smtp_host="localhost"`, `smtp_port=1025`, `smtp_username: str | None = None`, `smtp_password: SecretStr | None = None`;
  - `smtp_from="MicroHub <no-reply@microhub.local>"`, `smtp_starttls=False`;
  - `public_web_url: HttpUrl = HttpUrl("http://localhost:5173")`;
  - `web_origins: list[str] = ["http://localhost:5173"]`, `trusted_proxy_ips: list[str] = []`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_smtp_mailer_sends_through_smtplib(monkeypatch):  # fake smtplib.SMTP records sendmail args; to/from/subject match
async def test_smtp_mailer_wraps_errors_in_mail_error(monkeypatch):  # SMTP raises OSError -> MailError, message has no token
def test_links_put_the_token_in_the_fragment():  # verification_email(...,"http://w/verify-email#token=mht_x").text contains it; no "?token="
def test_setup_env_template_has_mail_settings(): ...
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Then run `docker compose up -d mailpit` and confirm <http://localhost:8025> loads.
- [ ] **Step 5: Commit** — `feat(shared): add SMTP mailer and Mailpit for development`

---

### Task 5: Registration, verification, login and sessions

**Files:**
- Create: `src/app/modules/identity/auth.py` (the flows; the business rules live here)
- Modify: `src/app/modules/identity/contract.py`
- Test: `tests/modules/identity/test_auth.py`

**Interfaces:**
- Consumes:
  - Task 1: the models and `normalize_email`;
  - Task 2: `validate_password`, `hash_password`, `verify_password`, `needs_rehash`, `verify_dummy`, `issue_token`, `hash_token`;
  - Task 3: `policies`, `throttle_key`, `blocked_until`, `record_failure`, `clear`;
  - Task 4: `Mailer` and the email builders.
- Produces, in `contract.py`, which delegates to `auth.py` with lazy imports like the existing functions:
  - **Request data:**
    - `class RequestMeta(Contract)`, with fields `ip_address: str | None` and `user_agent: str | None` (truncated to 255).
    - `class Register(Contract)`, with fields:
      - `email: str` and `password: str`;
      - `display_name: str` (1 to 100 characters);
      - `locale: str = "es-AR"` and `timezone: str = "America/Argentina/Buenos_Aires"`.
  - **Results:**
    - `class LoginResult(Contract)`, with fields `user: UserInfo`, `session_id: UUID`, `session_token: str` and `expires_at: datetime`.
    - `class AuthenticatedUser(Contract)`, with fields `user_id: UUID` and `session_id: UUID`.
    - `class SessionInfo(Contract)`, with fields:
      - `id: UUID` and `client: SessionClient`;
      - `user_agent: str | None` and `ip_address: str | None`;
      - `created_at: datetime` and `last_seen_at: datetime`;
      - `current: bool`.
  - **Errors** (`AppError` subclasses):
    - `InvalidCredentialsError` (`invalid_credentials`);
    - `EmailNotVerifiedError` (`email_not_verified`);
    - `TooManyAttemptsError` (`too_many_attempts`), which carries `retry_after_seconds: int`;
    - `InvalidOrExpiredTokenError` (`invalid_or_expired_token`);
    - `SessionNotFoundError` (`session_not_found`).
  - **Functions.** Each one commits its own transaction and sends email only after the commit.
    - `register(session, mailer, data: Register, meta: RequestMeta, settings: Settings) -> None`. It applies the three cases from the spec. `validate_password` runs first, so a weak password raises `WeakPasswordError`, whether or not the email exists. Over its throttle, it returns without sending.
    - `verify_email(session, token: str) -> None`.
    - `login(session, mailer, email: str, password: str, client: SessionClient, meta: RequestMeta, settings: Settings) -> LoginResult`. It follows the spec's seven steps in order.
    - `authenticate(session, token: str, settings: Settings) -> AuthenticatedUser | None`. It enforces the idle and absolute expiry, and touches `last_seen_at` at most every 5 minutes.
    - `logout(session, auth: AuthenticatedUser, meta: RequestMeta) -> None`.
    - `list_sessions(session, auth: AuthenticatedUser) -> list[SessionInfo]`.
    - `revoke_session(session, auth: AuthenticatedUser, session_id: UUID, meta: RequestMeta) -> None`. It raises `SessionNotFoundError` for a session that is another user's, unknown, or already revoked.
    - `revoke_other_sessions(session, auth: AuthenticatedUser, meta: RequestMeta) -> int`.
  - `suspend_user(session, user_id: UUID) -> None`: sets `SUSPENDED` and revokes every session with reason `user_suspended`.
  - **Internal helper,** reused by Task 6: `_issue_one_time_token(session, user_id, purpose) -> str`. It marks earlier unused tokens of the same purpose as used, and returns the plain token.
  - **Internal helper:** `_record_event(session, type, user_id, meta, data)`. It always passes `data` through `shared.redaction.sanitize`.

- [ ] **Step 1: Write the failing tests** (integration, with `FakeMailer`)

```python
async def test_register_creates_unverified_user_and_sends_verification(db_session): ...
async def test_register_existing_unverified_resends_verification(db_session): ...
async def test_register_existing_verified_sends_notice_and_creates_nothing(db_session): ...
async def test_register_rejects_weak_password_before_looking_up_the_email(db_session): ...
async def test_register_over_ip_limit_returns_silently_without_mail(db_session): ...
async def test_mail_failure_does_not_change_the_answer(db_session, caplog):  # FakeMailer(fail=True): no raise, EMAIL_SEND_FAILED event, token not in caplog.text
async def test_verify_email_marks_verified_and_token_is_single_use(db_session): ...
async def test_verification_token_expires_after_24_hours(db_session):  # set expires_at in the past
async def test_login_success_returns_token_whose_hash_is_stored(db_session): ...
async def test_login_unknown_email_runs_dummy_verification(db_session, monkeypatch): ...
async def test_login_wrong_password_and_unknown_email_raise_the_same_error(db_session): ...
async def test_login_unverified_with_right_password_raises_email_not_verified(db_session): ...
async def test_login_suspended_user_is_invalid_credentials(db_session): ...
async def test_login_blocked_account_raises_too_many_attempts_without_checking_password(db_session): ...
async def test_login_rehashes_outdated_hash(db_session):  # store a hash made with lower time_cost
async def test_email_is_normalized_everywhere(db_session):  # register " Ana@Mail.com ", login "ana@MAIL.com"
async def test_authenticate_rejects_revoked_idle_and_absolute_expired(db_session): ...
async def test_authenticate_touches_last_seen_at_most_every_5_minutes(db_session): ...
async def test_revoke_session_of_another_user_is_not_found(db_session): ...
async def test_revoke_other_sessions_keeps_the_current_one(db_session): ...
async def test_suspending_a_user_revokes_all_sessions(db_session): ...
async def test_no_password_or_token_in_events(db_session):  # scan AuthEvent.data for the plain values
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement** `auth.py` and the contract additions.
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(identity): add registration, login and sessions`

---

### Task 6: Password reset and change

**Files:**
- Modify: `src/app/modules/identity/auth.py`, `src/app/modules/identity/contract.py`
- Test: `tests/modules/identity/test_passwords_flow.py`

**Interfaces:**
- Consumes: from Task 5, `_issue_one_time_token`, `_record_event`, `AuthenticatedUser`, `RequestMeta` and the errors.
- Produces:
  - `forgot_password(session, mailer, email: str, meta: RequestMeta, settings: Settings) -> None`. It is silent for an unknown email and when over its throttles.
  - `reset_password(session, token: str, new_password: str, meta: RequestMeta) -> None`. It revokes all sessions with reason `password_reset` and sets `email_verified_at` if it was empty.
  - `change_password(session, auth: AuthenticatedUser, current_password: str, new_password: str, meta: RequestMeta, settings: Settings) -> None`. A wrong current password raises `InvalidCredentialsError` and counts on the `login-account` throttle. Success revokes the other sessions with reason `password_changed`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_forgot_unknown_email_sends_nothing_and_raises_nothing(db_session): ...
async def test_forgot_over_account_limit_sends_no_fourth_email_in_an_hour(db_session): ...
async def test_reset_sets_password_revokes_all_sessions_and_verifies_email(db_session): ...
async def test_reset_token_is_single_use_and_superseded(db_session):  # forgot twice; first token -> InvalidOrExpiredTokenError; second works once
async def test_reset_token_expires_after_30_minutes(db_session): ...
async def test_reset_rejects_weak_password_and_keeps_token_usable(db_session): ...
async def test_change_requires_current_password_and_counts_failures(db_session): ...
async def test_change_revokes_other_sessions_only(db_session): ...
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the full checks.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(identity): add password reset and change`

---

### Task 7: HTTP API

**Files:**
- Create:
  - `src/app/modules/identity/router.py`: the `/auth` endpoints, translation only;
  - `src/app/modules/identity/http.py`: cookie settings, `client_ip`, the Origin check, `require_user`;
  - `src/app/modules/identity/schemas.py`: request and response bodies.
- Modify:
  - `src/app/modules/identity/contract.py`: export `CurrentUser`;
  - `src/app/main.py`: include the router, and add `CORSMiddleware` with `allow_origins=settings.web_origins`, `allow_credentials=True`, and `X-Request-ID` in `expose_headers`.
- Test: `tests/modules/identity/test_router.py`, using `httpx.AsyncClient(ASGITransport(app))` with `app.dependency_overrides` for `get_session`, which yields `db_session`, and for `get_mailer`, which returns `FakeMailer`.

**Interfaces:**
- Consumes: every function from Tasks 5 and 6.
- Produces:
  - **`http.py`:**
    - `cookie_name(settings) -> str`.
    - `set_session_cookie(response, token, expires_at, settings) -> None` and `clear_session_cookie(response, settings) -> None`.
    - `client_ip(request, settings) -> str | None`. It follows the spec's "Client IP" rule with `settings.trusted_proxy_ips`.
    - `request_meta(request, settings) -> RequestMeta`.
    - `async require_user(request, session=Depends(get_session), settings=Depends(get_settings)) -> AuthenticatedUser`. It:
      - reads `Authorization: Bearer` and the cookie, and answers `401 not_authenticated` when both are present and differ;
      - for a cookie-authenticated method other than `GET`, `HEAD` or `OPTIONS`, requires an `Origin` (or else `Referer`) in `settings.web_origins`, or answers `403 origin_not_allowed`;
      - calls `authenticate`, and answers `401 not_authenticated` when it returns `None`.
  - **`contract.py`:** `CurrentUser = Annotated[AuthenticatedUser, Depends(require_user)]`. Other modules' routers use only this. The import of `require_user` happens inside a wrapper function, to avoid the import cycle.
  - **Routes** (status codes from the spec's table):
    - `POST /auth/register` → `202 {"status": "check_your_email"}`; `422` for a weak password.
    - `POST /auth/verify-email` → `204`; `400 invalid_or_expired_token`.
    - `POST /auth/login` (body `{email, password, client: "web" | "mobile"}`). Web gets `200` with the user and a `Set-Cookie`, and no token in the body. Mobile gets `200` with the user, the token and its expiry. Errors: `401`, `403 email_not_verified`, `429` with a `Retry-After` header.
    - `POST /auth/logout` → `204`, and clears the cookie.
    - `GET /auth/me` → the user.
    - `GET /auth/sessions` → the sessions.
    - `DELETE /auth/sessions/{id}` → `204`, or `404`.
    - `POST /auth/sessions/revoke-others` → `200 {"revoked": n}`.
    - `POST /auth/password/forgot` → `202`.
    - `POST /auth/password/reset` → `204`, and clears the cookie.
    - `POST /auth/password/change` → `204`.
  - **Error bodies:** `{"error": {"code": ..., "message": ...}}` for every `AppError`.

- [ ] **Step 1: Write the failing tests** (integration)

```python
async def test_full_web_flow_register_verify_login_me_logout(db_session): ...
async def test_register_known_and_unknown_email_get_identical_responses(db_session): ...
async def test_forgot_known_and_unknown_email_get_identical_responses(db_session): ...
async def test_login_wrong_password_and_unknown_email_get_identical_responses(db_session): ...
async def test_web_login_sets_cookie_flags_and_no_token_in_body(db_session):  # test env: mh_session, HttpOnly, SameSite=Lax, Path=/, Max-Age=5184000, no Secure
async def test_production_cookie_is_host_prefixed_and_secure(): ...  # unit: cookie_name/set_session_cookie with environment="production"
async def test_mobile_login_returns_token_and_bearer_works(db_session): ...
async def test_cookie_post_from_foreign_origin_is_403(db_session): ...
async def test_cookie_post_without_origin_or_referer_is_403(db_session): ...
async def test_bearer_post_without_origin_is_allowed(db_session): ...
async def test_cookie_and_bearer_mismatch_is_rejected(db_session): ...
async def test_throttled_login_answers_429_with_retry_after(db_session): ...
async def test_delete_guessed_session_id_is_404(db_session): ...
async def test_forwarded_for_is_ignored_from_untrusted_peer(): ...  # unit on client_ip
async def test_forwarded_for_uses_rightmost_untrusted_from_trusted_proxy(): ...
async def test_cors_allows_configured_origin_with_credentials(db_session): ...
async def test_no_password_or_token_in_logs(db_session, caplog): ...  # run the full flow; assert neither plain value in caplog.text
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement** `http.py`, `schemas.py`, `router.py`, the export, and the wiring in `main.py`.
- [ ] **Step 4: Run the tests and the full checks.** Then run it live:
  1. `docker compose up -d postgres mailpit`, then `uv run uvicorn app.main:app`.
  2. Register with `curl`.
  3. Read the verification email at <http://localhost:8025>.
  4. Verify, log in with a cookie jar, call `/auth/me`, then log out.

  Expected: each step answers as specified.
- [ ] **Step 5: Commit** — `feat(identity): expose authentication over HTTP`

---

### Task 8: CLI, setup and docs

**Files:**
- Create: `src/app/modules/identity/cli.py`
- Modify:
  - `src/app/cli.py`: register the identity CLI;
  - `backend/README.md`: an "Authentication" section covering Mailpit, the new settings, `set-password`, and the same-site hosting note; plus the env vars table, and the `--owner-email` note under first workspace creation.
- Test: `tests/modules/identity/test_cli.py`

**Interfaces:**
- Consumes: `validate_password`, `hash_password`, `normalize_email`, and the session-revocation query from Task 5.
- Produces the command `set-password --email <email>`. It:
  - reads the password twice with `getpass.getpass`, and stops with "Passwords do not match" if they differ;
  - validates it;
  - upserts `user_passwords`;
  - sets `email_verified_at` if it is empty;
  - revokes all the user's sessions with reason `password_set_by_cli`;
  - prints `Password set for <email>.`

  An unknown email prints `Error [user_not_found]: No user with email <email>` and exits 1.

- [ ] **Step 1: Write the failing tests** (integration; monkeypatch `getpass.getpass`)

```python
async def test_set_password_lets_the_owner_log_in(db_session): ...
async def test_set_password_mismatch_changes_nothing(db_session): ...
async def test_set_password_weak_password_is_rejected(db_session): ...
async def test_set_password_unknown_email_exits_1(db_session): ...
```

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement the command and the README.**
- [ ] **Step 4: Run the tests and the full checks.** Then, live:
  1. Run `create-workspace ... --owner-email you@x.com`.
  2. Run `set-password --email you@x.com`.
  3. Log in with `curl`.

  Expected: `200`.
- [ ] **Step 5: Commit** — `feat(identity): add set-password command and auth docs`

---

## Delivery

The forecast is about 2,000 authored changed lines, over the ~400-line budget. Each task is its own commit.

Planned slices, one pull request each, stacked on `main` in this order:
1. Tasks 1–3: storage, primitives, throttles.
2. Task 4: mail.
3. Tasks 5–6: flows.
4. Tasks 7–8: HTTP and CLI.

Every slice touches security (high-risk item 2). Each one gets an independent review before merge.
