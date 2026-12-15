# Design: our own authentication

- Date: 2026-12-15
- Issue: #35
- Supersedes: [ADR-0003](../../decisions/0003-identity-provider.md) (external identity provider)

## Intent

People who use the product need to log in: the partner's React dashboard and the Flutter app. We build authentication inside the backend instead of running an external identity provider (Zitadel, Logto). The reasons:

- One less service to deploy, upgrade and back up.
- We control the whole flow, the data and the failure modes.
- Comparing providers was turning into a long detour.

Building it ourselves moves the security work onto us. The goal is a login that is **as hardened as we can reasonably make it**, following OWASP's authentication, session management and password storage cheat sheets, and NIST SP 800-63B for password rules.

WhatsApp contacts do not log in. They stay `contacts` identified by their channel ([02-tenancy-and-identity](../../architecture/02-tenancy-and-identity.md)).

## Goals

1. Registration with email and password, and email verification before the first login.
2. Login and logout. The same session mechanism serves the web dashboard (cookie) and the Flutter app (bearer token).
3. Sessions that can be revoked immediately: logout, "log out other devices", and automatic revocation when the password changes or is reset.
4. Password reset by email, and password change while logged in.
5. Brute-force protection without Redis.
6. No user enumeration through responses or response times.
7. An audit trail of authentication events, without secrets.
8. A FastAPI dependency that other routers use to get the authenticated user. Workspace membership checks stay in each use case (AGENTS.md rules 1 and 2).

## Non-goals (this design)

- MFA (TOTP) and passkeys. They come next; the design leaves room for them (see "Later").
- "Log in with Google" or any social login.
- Acting as an OIDC provider for other applications.
- HTTP endpoints to create workspaces or manage members. That is the next design. It builds on the dependency from goal 8.
- Login for contacts.

## Anti-goals (failure even if it works)

- Long-lived tokens in browser `localStorage`.
- A token we cannot revoke before it expires (no stateless JWT sessions).
- Any response, error or timing that tells whether an email is registered.
- A password, session token or one-time token in logs, traces, events, audit rows, or any response after it was issued.
- Storing a session token or one-time token in plain text.

## Constraints

- **Modules, not layers** ([ADR-0006](../../decisions/0006-modular-monolith-without-layers.md)). Authentication lives in the existing `identity` module, which owns `users`. Other modules use it only through `identity/contract.py`.
- **Postgres is the only infrastructure** ([ADR-0002](../../decisions/0002-postgres-first-infrastructure.md)). Rate limiting and sessions use tables, not Redis.
- **Dependencies are open source.** One new dependency: `argon2-cffi` (MIT). It is the standard Argon2 binding; writing the hash ourselves is out of the question. Email goes through the standard library's `smtplib`, run in a thread; no new mail library.
- **Mail in development:** a Mailpit container (MIT) in `docker-compose.yml`. It catches every email, and its web UI shows them at <http://localhost:8025>. The production SMTP provider is configuration, decided at deploy time.

## Approaches

| Approach | Trade-offs | Verdict |
|---|---|---|
| **A. Own auth, opaque sessions stored in Postgres** | One table lookup per request (an indexed primary-key read). Revocation is immediate and simple. No signing keys to manage or rotate. | **Chosen** |
| B. Own auth, short JWT access token + refresh token | Saves the lookup, but revocation only takes effect when the access token expires, or needs a deny list, which is a table lookup again. Adds key management and two token lifetimes. | Rejected: more moving parts for a saving we do not need |
| C. External provider (Logto or Zitadel) | Mature flows and MFA included, but another service to run, upgrade and secure, and integration work on three clients. | Rejected by the team after the comparison |

The login method was also decided: **email and password**, rather than a one-time code by email. People use the dashboard daily, and a code per login makes every login depend on email delivery.

## Design

### Data (all tables owned by `identity`)

- **`users`** (existing): add `email_verified_at` (nullable). Email is stored normalized: trimmed and lowercased. Uniqueness is on that normalized value.
- **`user_passwords`**: `user_id` (primary key, foreign key to `users`), `password_hash`, `changed_at`. It is a separate table so a password hash can never travel in `UserInfo`, and a user can exist without a password (owners created by the CLI).
- **`auth_sessions`**:
  - `id`, `user_id`, and `token_hash` (unique);
  - `created_at`, `last_seen_at`, `expires_at` (absolute), `revoked_at`, `revoked_reason`;
  - `client` (`WEB` or `MOBILE`), plus a truncated `user_agent` and the `ip_address`, both shown in the sessions list.
- **`auth_one_time_tokens`**:
  - `id`, `user_id`, `purpose` (`VERIFY_EMAIL` or `RESET_PASSWORD`), and `token_hash` (unique);
  - `expires_at` and `used_at`.

  Issuing a new token of a purpose invalidates the user's earlier unused ones of that purpose.
- **`auth_throttles`**: `key` (primary key), `failures`, `window_started_at`, `blocked_until`. A key is a scope plus a value: `login-ip:<ip>`, `login-account:<email hash>`, `register-ip:<ip>`, `forgot-ip:<ip>`, `forgot-account:<email hash>`. The email inside a key is a SHA-256 hash, so the table holds no addresses.
- **`auth_events`**: `id`, `user_id` (nullable), `type`, `ip_address`, `user_agent`, `created_at`, `data` (JSON, passed through `sanitize`).
  - Types: `registered`, `email_verified`, `login_succeeded`, `login_failed`, `login_throttled`, `logged_out`, `session_revoked`, `password_changed`, `password_reset_requested`, `password_reset`.

### Secrets and tokens

- **Passwords:** Argon2id through `argon2-cffi`'s `PasswordHasher` with its defaults (RFC 9106 low-memory profile). On a successful login, if `check_needs_rehash` says the parameters changed, the password is rehashed and saved.
- **Session tokens and one-time tokens:**
  - 32 random bytes from `secrets.token_urlsafe`, with a readable prefix (`mhs_` for sessions, `mht_` for one-time tokens) so leaked tokens are easy to spot.
  - Stored only as SHA-256. That is safe because the tokens are random, not chosen by people.
  - A token is shown once, when it is issued, and never again.
- **Lookups:** a token is found by its hash with an indexed equality lookup, so timing does not depend on how much of it matches.

### Password rules (NIST SP 800-63B)

- 12 to 128 characters, counted after Unicode NFKC normalization. The maximum bounds the hashing cost.
- No composition rules: symbols and uppercase are not required.
- Rejected if it contains the full email, or its local part when that has 4 or more characters, or appears in a bundled list of common passwords. The list has about 10,000 passwords of 12 to 128 characters from a published list with a compatible license.
- Every rule failure returns `422` with a specific message. These messages concern the password, never the account.

### Flows and endpoints (`/auth`, in the `identity` module router)

| Endpoint | Behavior |
|---|---|
| `POST /auth/register` `{email, password, display_name}` | **Always** answers `202` with the same body. If the email is new, it creates the user, the password and a verification token, and sends the verification email. If the email exists but is unverified, it resends the verification. If the email exists and is verified, it sends a "someone tried to register with your email" notice. `locale` and `timezone` default to `es-AR` and `America/Argentina/Buenos_Aires`, and can be sent. |
| `POST /auth/verify-email` `{token}` | Marks the email verified and consumes the token. An invalid, used or expired token gets `400 invalid_or_expired_token`. It does not log the user in. |
| `POST /auth/login` `{email, password, client}` | See "Login" below. |
| `POST /auth/logout` | Revokes the current session and clears the cookie. Answers `204`. |
| `GET /auth/me` | The current user (`UserInfo`). |
| `GET /auth/sessions` | The user's active sessions, marking the current one. Token hashes are never included. |
| `DELETE /auth/sessions/{id}` | Revokes one of the user's own sessions. Another user's session id, or a guessed id, answers `404`, never `403`. |
| `POST /auth/sessions/revoke-others` | Revokes every session except the current one. |
| `POST /auth/password/forgot` `{email}` | **Always** `202`. If the account exists, it issues a reset token (valid 30 minutes) and sends the email. |
| `POST /auth/password/reset` `{token, new_password}` | Sets the password, consumes the token, revokes **all** sessions, and marks the email verified (receiving the email proves ownership). |
| `POST /auth/password/change` `{current_password, new_password}` | Requires the current password, and counts toward the login throttle. Revokes every **other** session. |

**Login:**

1. Check the throttles for the IP and the account. If either is blocked, answer `429` with `Retry-After`, record `login_throttled`, and do not check the password.
2. Load the user by normalized email. If there is no user, or no password, verify the password against a fixed dummy Argon2 hash anyway, so the response time is the same. Then fail.
3. On failure, count it on both throttles, record `login_failed`, and answer `401 invalid_credentials` with the same body every time.
4. If the password is right but the email is not verified, answer `403 email_not_verified` and resend the verification email (subject to its throttle). Only someone who knows the password learns that the account exists.
5. A suspended user gets the same `401` as a wrong password.
6. On success:
   - reset the account throttle;
   - rehash the password if needed;
   - create the session and record `login_succeeded`.
7. The session reaches the client in one of two ways:
   - **`client: "web"`:** the token goes only in the cookie. The body has the user, without the token. Every browser client uses this: the React dashboard **and the Flutter app when it runs on the web**, which is its first target ([09-frontend](../../architecture/09-frontend.md)). A browser has no secure storage, so a bearer token there would end up in `localStorage`.
   - **`client: "mobile"`:** only for the native Android and iOS builds, later. The token goes in the body. The app keeps it in the platform's secure storage and sends it as `Authorization: Bearer`.

**Brute-force limits** (starting values; they live in settings):

- **Per account:** after 5 failures, the account is blocked for 1 minute. The block doubles with each further failure, up to 1 hour. It resets after a success, or after 24 hours without failures.
- **Per IP:** 30 failures in 15 minutes block that IP for 15 minutes.
- **Registration and forgot-password:** 10 per hour per IP. Forgot-password also has a limit of 3 per hour per account.
- When a limit is hit on `register` or `forgot`, the endpoint still answers `202` and silently skips the email. A `429` there would tell an attacker the address exists.

The per-account block can be abused to lock someone out. Its cap of 1 hour bounds that harm. Unlocking it by email comes later, with MFA.

### Sessions

- **Lifetimes:** a session expires after **14 days without use**, and in any case **60 days after it was created**. `last_seen_at` is written at most once every 5 minutes per session, to limit writes.
- **Authentication dependency:** every authenticated request resolves the session by token hash. It rejects the request (`401`) if the session is missing, revoked, past its absolute expiry, or idle for longer than 14 days. The dependency gives use cases an `AuthenticatedUser` (`user_id`, `session_id`).
- **Where the token comes from:** a bearer header wins if present; otherwise the cookie is used. A request that sends both with different tokens is rejected.
- **Cookie:**
  - `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`, and no `Domain`. In production it is named `__Host-mh_session`.
  - `Max-Age` is the absolute lifetime.
  - With `ENVIRONMENT` set to `local` or `test` it is `mh_session`, without `Secure`, so it works over plain HTTP on localhost. `staging` and `production` always use the `__Host-` cookie with `Secure`.
- **CSRF** (only for state-changing requests authenticated by cookie):
  - the `Origin` header, or `Referer` when `Origin` is missing, must match one of the configured `WEB_ORIGINS`;
  - otherwise the answer is `403`;
  - combined with `SameSite=Lax`, this is OWASP's recommended defense for this setup. Bearer requests are exempt, because the browser never sends them by itself.
- **CORS:** allows only `WEB_ORIGINS`, with credentials. `WEB_ORIGINS` lists the dashboard and the Flutter web app.
- **Hosting constraint:** the API, the dashboard and the Flutter web app must be served on the **same site**, meaning the same registrable domain (for example `api.example.com`, `panel.example.com`, `app.example.com`). With `SameSite=Lax`, a browser does not send the cookie on `fetch` to another site. This constraint joins the open "Hosting" decision.
- **Suspension:** suspending a user revokes all their sessions.

### Client IP

- The IP used by the throttles and by `auth_events` is the socket peer address.
- Behind a reverse proxy, a new setting `TRUSTED_PROXY_IPS` (empty by default) lists the proxies. Only when the request comes from one of them, the client IP is taken from `X-Forwarded-For`: the rightmost address that is not a trusted proxy.
- A forwarded header from any other address is ignored. Trusting it blindly would let anyone dodge the IP limits.

### Email

- A `Mailer` protocol in `shared/mail.py`, with `SmtpMailer` (standard-library `smtplib` in a thread, STARTTLS when configured) and a fake for tests.
- Messages are plain text plus simple HTML, in Spanish, short.
- **Links:** `{PUBLIC_WEB_URL}/verify-email#token=…` and `{PUBLIC_WEB_URL}/reset-password#token=…`. The token goes in the URL fragment, so it never reaches a web server log. The dashboard page reads it and calls the API.
- **Sending:** happens after the database commit. A send failure is logged (without the token) and recorded as an event; the user can ask again. When the platform gets its jobs table and outbox (AGENTS.md rule 7), email moves there.
- **New settings:**
  - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` (`SecretStr`), `SMTP_FROM`, `SMTP_STARTTLS`;
  - `PUBLIC_WEB_URL` (the dashboard; both apps' users get their verify and reset links there) and `WEB_ORIGINS`.
- **Development defaults:** point SMTP to Mailpit. `setup` adds them to the `.env` template and checks that Mailpit answers.

### Existing users and the CLI

- Logging in requires an email. `users.email` stays nullable, because a user without one is valid data, but such a user cannot log in until an email is set. That is out of scope here; `create-workspace` should be run with `--owner-email`, and the README says so.
- Owners created by `create-workspace` have no password. Two ways to set one:
  - the forgot-password flow;
  - a new command, `set-password --email <email>`. It reads the password with `getpass`, never from arguments or the environment, applies the same rules, and marks the email verified (whoever runs it has database access). It does not touch sessions other than revoking them all.
- The migration lowercases existing emails. If two existing users collide after lowercasing, the migration stops with a clear error instead of merging them. There is only development data today.

### Logging and audit

- `password`, `*_password` and `token` fields are already redacted by `shared/redaction.py`. Tests assert that no password or token from these flows appears in logs or `auth_events`.
- Every row in `auth_events` keeps the IP and user agent. Retention is not decided yet; it joins the open "Privacy and retention" decision.

## Testing (what must be proven)

- **Unit tests:** password rules, token generation and hashing, throttle arithmetic (block doubling, the cap, windows), and cookie attributes per environment.
- **API integration tests:**
  - each endpoint's happy path;
  - identical bodies and status codes for a registered and an unregistered email (register, forgot, login);
  - the dummy hash is verified for an unknown email;
  - the throttle blocks and recovers;
  - expired, used and reused one-time tokens are rejected;
  - an idle-expired, absolutely-expired or revoked session is rejected;
  - a reset revokes every session, and a change revokes the others;
  - another user's session id answers `404`;
  - a cookie request from a foreign `Origin` answers `403`;
  - bearer and cookie behave the same.
- **Secret handling:** no password or token in logs, events or responses (except the issuing response).
- **Migration:** up, down and up; a collision on lowercased email stops it.

## Later (left room for, not built)

- TOTP MFA (a `user_mfa_factors` table, and a login step between the password check and session creation), then passkeys.
- Unlocking by email when an account is blocked.
- Checking new passwords against breached-password lists (Have I Been Pwned k-anonymity API).
- Social login.

## Left to the builder

- The exact module file split inside `identity`: router, service, and a `dependencies` exposed through the contract.
- The common-passwords list and its license check.
- The exact email texts.
- Indexes beyond the unique ones named here.
- How `setup` checks Mailpit.
