# Backend

FastAPI + PostgreSQL modular monolith. Architecture: [ADR-0006](../docs/decisions/0006-modular-monolith-without-layers.md). Tooling: [ADR-0007](../docs/decisions/0007-backend-tooling.md).

## Run it

You need two tools: **Docker** (runs PostgreSQL) and **uv** (installs Python 3.13 and every dependency, uvicorn included). You do not install Python yourself.

### 1. Install the tools (once)

**macOS**

```bash
brew install --cask docker-desktop               # then open Docker Desktop once
curl -LsSf https://astral.sh/uv/install.sh | sh  # then open a new terminal
```

**Windows** (PowerShell)

```powershell
winget install Docker.DockerDesktop              # restart, then open Docker Desktop once
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Linux** (Ubuntu or Debian)

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER                    # log out and back in
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Without Homebrew or winget, use the installers from [Docker](https://docs.docker.com/get-started/get-docker/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). Optional: `cloudflared`, only to receive WhatsApp messages on your machine (`setup` shows how to install it).

### 2. Set up the backend

```bash
git clone https://github.com/gabrielcopa96/MicroHub-bot.git
cd MicroHub-bot/backend
uv sync                                          # first run downloads Python 3.13
uv run python -m app.cli setup
```

`setup` is guided. It asks for your operating system (the detected one is the default), then checks each step and stops with the next thing to do when one fails:

| Step | When it fails |
|---|---|
| Docker, Docker Compose, Docker running | prints the install or start command for your system |
| `.env` | offers to create it with local defaults |
| Settings | names the invalid or missing variable |
| PostgreSQL reachable | offers to start the container (`docker compose up -d postgres`) |
| User and password | says the database rejected them |
| Database exists | offers to create it |
| Migrations | offers to apply them |
| Empty database | offers a first workspace and a published chatbot |
| Mailpit | at the end, reports `✓ Mailpit answers` or the command to start it (informational) |

It asks before changing anything and can run again at any time. Environment variables override `.env`.

### 3. Start the API

```bash
uv run uvicorn app.main:app --reload
```

Open <http://localhost:8000/docs> for the generated OpenAPI documentation. Stop it with Ctrl+C; stop PostgreSQL with `docker compose stop postgres` from the repository root.

### 4. Optional: the AI agent and WhatsApp

Add `OPENAI_API_KEY` to `backend/.env` to turn on the agent; without it, free-text messages get a placeholder reply. Try your chatbot from the terminal, without any channel:

```bash
uv run python -m app.cli chat --workspace-id <id> --chatbot-id <id>
```

Each reply shows its route (`DETERMINISTIC` for greetings and commands, `GRAPH` for the agent), model, tokens and cost, and is recorded in `executions` like a channel message. For WhatsApp, see [WhatsApp webhook](#whatsapp-webhook) below. Run `setup` again to confirm what is configured.

### 4a. Manage the chatbot from the dashboard

Everything the CLI does to a chatbot (create it, edit its draft, look at its versions, restore one and publish) is also an HTTP API, under `/workspaces/{id}/chatbots` (OWNER and ADMIN write, other active members read):

| Route | Does |
|---|---|
| `GET /` and `POST /` | list the workspace's chatbots; create one with its first draft |
| `GET /{id}` and `GET /{id}/versions` | the chatbot's state; its kept versions, newest first |
| `PUT /{id}/draft` | replace the draft with a configuration |
| `POST /{id}/versions/{n}/restore` | copy a version into a new draft |
| `POST /{id}/publish` | publish the draft |

A configuration has a prompt made of fixed sections (`role`, `tone`, `business`, `rules`), optional free-form `instructions`, the model, the enabled tools and the identity policy. The exact shapes are in [`contracts/openapi.json`](../contracts/openapi.json).

### 4a-bis. Workspaces and members

A signed-in user manages workspaces and their team over HTTP (routes in `/docs`):

- `POST /workspaces` creates one (the caller becomes its owner, plan `free`); `GET /workspaces` lists mine with my role; `GET`/`PATCH /workspaces/{id}` read and rename it (name, timezone, locale).
- `GET /workspaces/{id}/members` lists the team; `PATCH`/`DELETE /workspaces/{id}/members/{user_id}` change a role or remove a member. Removing yourself leaves the workspace.
- Every active member reads. Owners and admins write. The owner never changes or leaves; an admin manages only advisors, testers and viewers. These rules live in `modules/workspaces/policy.py`.
- Someone who is not an active member gets `404 workspace_not_found`; a member without the right gets `403 forbidden`.

Invitations, by email:

- `POST /workspaces/{id}/invitations` (owner or admin) stores an invitation for an address with a role (`ADMIN`, `ADVISOR`, `TESTER` or `VIEWER`, never `OWNER`) and emails a one-time link, `<PUBLIC_WEB_URL>/invitations#token=...`, valid 7 days. Only the SHA-256 of the token is stored. If the email cannot be sent, nothing is saved (`502 mail_failed`).
- `GET /workspaces/{id}/invitations` lists the open ones (never the token); `DELETE .../{invitation_id}` revokes one, under the same role rules as removing a member.
- `POST /invitations/accept` with `{"token": ...}`, signed in with the **verified email the invitation was sent to**, creates the membership with the invited role (a removed member is reactivated). An unknown, used, revoked, expired or wrong-email token is always the same `404 invitation_not_found`.
- An address that is already a member is a `409 member_already_exists`, one with an open invitation a `409 invitation_already_exists`, and a workspace holds at most 50 open invitations (`422 too_many_invitations`).

Micro-apps, per workspace:

- `GET /workspaces/{id}/microapps` lists every registered micro-app (`key`, `name`, `description`) with whether the workspace has it enabled; every active member reads.
- `PUT /workspaces/{id}/microapps/{key}` with `{"enabled": true|false}` switches one (owner or admin). An unknown key is `404 microapp_not_found`. Switching off removes its tools from the workspace's chatbots; its settings are kept. These routes live in `chatbot/microapps_router.py` because only the chatbot reads the manifests.

### 4b. Optional: the web chat widget

The widget is a script that any site embeds with one tag ([design](../docs/superpowers/specs/2026-12-16-web-chat-widget-design.md), [ADR-0011](../docs/decisions/0011-web-chat-widget.md)). To try it locally:

```bash
# 1. Build the script (the API serves widget/dist/widget.js)
cd ../widget && npm ci && npm run build && cd ../backend

# 2. Create a web channel that allows the origin of your test page
uv run python -m app.cli add-web-channel --workspace-id <id> --chatbot-id <id> --origin http://localhost:5500
#    It prints the public key (pk_...). Optional look and per-page rules:
uv run python -m app.cli set-widget-settings --workspace-id <id> --channel-id <id> --file settings.json
uv run python -m app.cli set-page-rules --workspace-id <id> --channel-id <id> --file rules.json

# 3. Start the API and serve the example page from the allowed origin
uv run uvicorn app.main:app --reload
cd ../widget/examples && python3 -m http.server 5500   # in another terminal
```

Put the key in `widget/examples/index.html` (`data-key`) and open <http://localhost:5500>. A request whose `Origin` is not allowed is refused, so the page must be served from the origin you registered. The dashboard manages the same things through the admin API under `/workspaces/{id}/…web-channels` (OWNER and ADMIN write, other active members read). Without a build, `/widget/v1/widget.js` answers `404 widget_not_built`.

### 4c. Optional: page knowledge

A tenant gives the URL of one of their pages, a model reads it, and the tenant reviews what it learned before the chatbot may use it ([design](../docs/superpowers/specs/2026-12-16-page-knowledge-design.md), [ADR-0012](../docs/decisions/0012-page-knowledge.md)). It needs a model (`OPENAI_API_KEY`, see above), a chatbot with a web channel, and a page on one of that channel's origins:

```bash
uv run python -m app.cli analyze-page --workspace-id <id> --chatbot-id <id> --user-id <owner or admin id> --url https://shop.example.com/prices
#    prints each step as it happens and saves the result as a DRAFT
uv run python -m app.cli approve-knowledge --workspace-id <id> --chatbot-id <id> --user-id <id> --source-id <id>
```

Until it is approved the chatbot knows nothing of the page. Once approved, the chatbot gets a `knowledge.search` tool by itself (it is not part of its configuration) and looks things up by what the visitor asks, from any page. Analyzing a page again keeps the approved version answering until the new draft is approved.

The dashboard uses the same service through the admin API, under `/workspaces/{id}/chatbots/{id}/knowledge` (OWNER and ADMIN write, other active members read):

| Route | What it does |
|---|---|
| `POST /analyze` with `{"url": "..."}` | Streams the analysis as server-sent events: `started`, `fetching`, `fetched`, `reading`, `section`, `chunk`, `done` (or `error`). Closing the connection cancels it and removes the draft. A refused address, a limit or an analysis already running answer a normal JSON error before streaming. |
| `GET /sources`, `GET /sources/{id}` | The pages, with their approved and draft chunks. |
| `PATCH` and `DELETE /sources/{id}/chunks/{chunk_id}` | Edit or remove a chunk of the draft. |
| `POST /sources/{id}/approve`, `POST /sources/{id}/discard-draft`, `DELETE /sources/{id}` | Make the draft the approved version, drop it, or remove the page. |

To try it without spending on a model, point `LLM_BASE_URL` at any OpenAI-compatible server and serve a test page locally. Pages on `localhost` and other internal addresses are fetched only when `ENVIRONMENT=local`. `localhost` works: if its first address (for example `::1`) refuses the connection, the fetcher tries the next checked one (`127.0.0.1`). Register the exact origin you serve the page from in a web channel.

### Management commands

Tenants are created from the command line. Pass `--owner-email`: without an email the owner cannot log in. Then give the owner a password with `set-password` (see [Authentication](#authentication)).

```bash
uv run python -m app.cli create-workspace \
  --name "Barber Shop" --slug barber-shop \
  --timezone America/Argentina/Buenos_Aires \
  --owner-name "Gabriel" --owner-email gabriel@example.com
uv run python -m app.cli set-password --email gabriel@example.com
uv run python -m app.cli --help   # every command
```

Chatbot configuration lives in the database (`chatbot_versions`); the JSON file is only how the command receives it. Every save creates a new version and keeps the previous one, up to 10 versions per chatbot (the oldest retired ones are deleted first). `list-chatbot-versions` shows them, and `restore-chatbot-version --version N` copies one into a new draft; publish it to use it.

Each module registers its commands in its own `cli.py`; `app/cli.py` lists them.

### Environment variables

| Variable | Required | Example |
|---|---|---|
| `DATABASE_URL` | yes | `postgresql+asyncpg://microhub:microhub@localhost:5433/microhub` |
| `ENVIRONMENT` | no (default `local`) | `local`, `test`, `staging`, `production` |
| `LOG_LEVEL` | No | `DEBUG`, `INFO` (default), `WARNING` or `ERROR`. Staging and production log JSON lines; local and test log readable text. |
| `AUTH_LOGIN_ACCOUNT_MAX_FAILURES`, `AUTH_LOGIN_ACCOUNT_BLOCK_SECONDS`, `AUTH_LOGIN_ACCOUNT_MAX_BLOCK_SECONDS` | no | Login throttle per account: defaults `5`, `60`, `3600`. After the maximum failures the block lasts the block seconds and doubles with each further failure, up to the cap. It resets after 24 hours without failures. |
| `AUTH_LOGIN_IP_MAX_FAILURES`, `AUTH_LOGIN_IP_WINDOW_SECONDS`, `AUTH_LOGIN_IP_BLOCK_SECONDS` | no | Login throttle per IP: defaults `30`, `900`, `900`. |
| `AUTH_REGISTER_IP_PER_HOUR`, `AUTH_FORGOT_IP_PER_HOUR`, `AUTH_FORGOT_ACCOUNT_PER_HOUR` | no | Requests per hour for register (per IP) and forgot (per IP, per account): defaults `10`, `10`, `3`. Past the limit the block lasts the rest of the hour. |
| `SMTP_HOST`, `SMTP_PORT` | no | SMTP server for emails (verification, password reset). Defaults `localhost` and `1025`, which is Mailpit. |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | no | Log in to the SMTP server only when a username is set. The password is never logged or shown. Default: none. |
| `SMTP_FROM` | no | Sender. Default `MicroHub <no-reply@microhub.local>`. |
| `SMTP_STARTTLS` | no | `true` to upgrade the connection with STARTTLS before logging in. Default `false`. |
| `PUBLIC_WEB_URL` | no | Base URL of the web dashboard, used in email links (the token goes in the `#token=` fragment). Default `http://localhost:5173`. |
| `WEB_ORIGINS` | no | JSON list of origins allowed to call the API from a browser. Default `["http://localhost:5173"]`. |
| `TRUSTED_PROXY_IPS` | no | JSON list of reverse-proxy IPs whose `X-Forwarded-For` is trusted. Default `[]`. |
| `WHATSAPP_APP_SECRET` | for WhatsApp | Meta app secret; verifies webhook signatures |
| `WHATSAPP_VERIFY_TOKEN` | for WhatsApp | any random string, also entered in Meta's webhook setup |
| `WHATSAPP_ACCESS_TOKEN` | for WhatsApp replies | Cloud API access token |
| `WHATSAPP_GRAPH_URL` | no (default `https://graph.facebook.com/v26.0`) | Graph API base URL |
| `OPENAI_API_KEY` | No | Enables the supervisor agent ([ADR-0009](../docs/decisions/0009-llm-provider.md)). Without it, messages the router does not handle get a placeholder reply. |
| `LLM_MODEL` | No | Default model when a chatbot version sets none. Default `gpt-6-luna`. |
| `LLM_BASE_URL` | No | Another OpenAI-compatible endpoint. Default: OpenAI. |
| `LLM_TIMEOUT_SECONDS` | No | Timeout per model call. Default `30`. |
| `KNOWLEDGE_ANALYSES_PER_HOUR` | No | Page analyses per workspace per hour. Default `20`. |
| `KNOWLEDGE_FETCH_TIMEOUT_SECONDS`, `KNOWLEDGE_MAX_PAGE_BYTES` | No | Time and size limits when downloading a page. Defaults `10` and `2097152`. |
| `KNOWLEDGE_MAX_SECTIONS` | No | Sections of a page the model reads (the rest is skipped). Default `8`, up to `20`. |
| `WIDGET_DIST_DIR` | No | Where the built `widget.js` is. Default `../widget/dist`. |
| `WIDGET_REPLY_TIMEOUT_SECONDS` | No | How long the web chat waits for a reply before answering with a fixed message. Default `25`. |
| `WIDGET_IP_PER_MINUTE`, `WIDGET_VISITOR_PER_MINUTE` | No | Web chat requests per client IP (default `120`) and messages per visitor (default `15`), per minute. |
| `WIDGET_NEW_VISITORS_PER_IP_PER_HOUR`, `WIDGET_NEW_VISITORS_PER_CHANNEL_PER_DAY` | No | Limits on new anonymous visitors. Defaults `10` and `500`. |

They can also go in `backend/.env` (ignored by Git). Without the WhatsApp values, the webhook answers 503.

### Email in development (Mailpit)

`docker compose up -d mailpit` (from the repository root) starts [Mailpit](https://mailpit.axllent.org/), which catches every email the backend sends. SMTP listens on `localhost:1025` (the default `SMTP_HOST`/`SMTP_PORT`) and you read the messages at <http://localhost:8025>. Nothing is delivered to real addresses. `setup` reports whether Mailpit answers. In staging and production, point the `SMTP_*` variables to a real provider.

### Authentication

The backend has its own email and password login ([ADR-0010](../docs/decisions/0010-own-authentication.md)). The endpoints are under `/auth`; the generated OpenAPI at <http://localhost:8000/docs> lists them.

Try it locally (Postgres and Mailpit running, API started):

1. `POST /auth/register` with `{"email", "password", "display_name"}` answers `202`. The verification email arrives in Mailpit at <http://localhost:8025>; its link carries the token after `#token=`.
2. `POST /auth/verify-email` with `{"token"}` answers `204`.
3. `POST /auth/login` with `{"email", "password", "client": "web"}` answers `200` and sets the session cookie (`mh_session` locally). Use `"client": "mobile"` to get the token in the body and send it as `Authorization: Bearer`.
4. `GET /auth/me` returns the user. `POST /auth/logout` ends the session.

Things to know:

- **Passwords:** 12 to 128 characters, not your email, not a common password. No composition rules.
- **Sessions:** opaque tokens stored only as a hash; 14 days idle, 60 days absolute. Resetting the password revokes every session; changing it revokes the others and keeps the current one.
- **Cookie requests that change state** (POST, DELETE) must come from an origin in `WEB_ORIGINS`, or they get `403`. Bearer requests are exempt.
- **Brute force:** failed logins block the account and the IP for growing periods (`429` with `Retry-After`); the limits are the `AUTH_*` variables above. Behind a reverse proxy, set `TRUSTED_PROXY_IPS` or every request looks like it comes from the proxy.
- **Staging and production** use the `__Host-mh_session` cookie with `Secure`, so they need HTTPS.
- **Same site:** the API, the dashboard and the Flutter web app must be served from the same registrable domain (for example `api.example.com`, `panel.example.com`). With `SameSite=Lax`, a browser does not send the cookie on requests to another site.
- **Owners created from the command line** have no password. Use `set-password --email <email>`: it asks for the password twice (never as an argument), marks the email verified and revokes the user's sessions. Or use the forgot-password flow.

### WhatsApp webhook

Meta needs a public HTTPS URL. Locally, expose the API with a tunnel (for example `cloudflared tunnel --url http://localhost:8000`) and register `<tunnel URL>/webhooks/whatsapp` with your verify token in Meta's WhatsApp settings. Then create a workspace, a chatbot, and its channel with the management commands (`add-whatsapp-channel` takes the phone number id Meta shows).

## Checks

```bash
uv run ruff format .          # format
uv run ruff check .           # lint
uv run mypy                   # strict type check
uv run pytest                 # unit tests (no database needed)
uv run pytest -m integration  # tests that need the Docker database (run migrations first)
```

Integration tests use the `db_session` fixture: everything they write is rolled back.

All of them must pass before a change is done.

## How the code is organized

```text
src/app/
├── main.py       # the map: every router is registered here
├── config.py     # settings, validated at startup
├── shared/       # building blocks with no business logic; anyone can import them
├── chatbot/      # product core (MVP step 1): chatbots, channels, router, agents
├── modules/      # platform: auth, workspaces, connectors, notifications, system
└── microapps/    # product: appointments, finance, ...
```

Each module lives in one folder and owns its data:

```text
<module>/
├── router.py       # HTTP endpoints
├── schemas.py      # HTTP request/response models
├── service.py      # business logic
├── repository.py   # queries (extends shared.repository.BaseRepository)
├── models.py       # tables (extend shared.database.WorkspaceOwnedModel)
├── contract.py     # PUBLIC: what other modules may call
├── events.py       # PUBLIC: what this module announces
└── manifest.py     # PUBLIC, micro-apps only: tools and agent offered to the chatbot
```

### How data flows through a request

```text
HTTP request
  -> router.py      validates input with a schema, gets a DB session
  -> service.py     applies the business rules
  -> repository.py  reads/writes this module's tables, always filtered by workspace
  <- service.py     returns a typed result, may publish events
<- router.py        returns a typed response schema
```

### How modules talk to each other

Two ways, both typed:

**1. Contract: "I need something from you now."**

```python
# microapps/finance/contract.py
class RecordIncome(Contract):
    workspace_id: UUID
    amount: Decimal
    source: str


class IncomeRecorded(Contract):
    income_id: UUID


async def record_income(session: AsyncSession, data: RecordIncome) -> IncomeRecorded: ...
```

**2. Event: "This happened; whoever cares can react."**

```python
# microapps/appointments/events.py
class AppointmentCompleted(DomainEvent):
    appointment_id: UUID
    amount: Decimal


# microapps/finance subscribes to it; appointments never knows finance exists.
```

Rules (from ADR-0006):

- Never import another module's `router`, `service`, `repository`, or `models`.
- Platform modules (`modules/`) never import micro-apps (`microapps/`).
- The chatbot (`chatbot/`) reads micro-apps only through their `manifest.py`.
- No joins or ORM relationships across modules; reference other modules' records by ID.
- `shared/` contains no business logic.

## Building blocks in `shared/`

| File | What it gives you |
|---|---|
| `contracts.py` | `Contract`: strict, immutable Pydantic base (rejects unknown fields, no type coercion) |
| `events.py` | `DomainEvent` and the in-process `EventBus` (not durable yet; see the module docstring) |
| `database.py` | `Base`, `WorkspaceOwnedModel` (`id` + `workspace_id` with a foreign key to `workspaces`), `str_enum` column type, `get_session` dependency |
| `repository.py` | `BaseRepository[Model]` with workspace-scoped `get` and `add` |
| `errors.py` | `AppError`: base for expected business errors, with a stable `code` |

## Adding a module

1. Create the folder under `modules/` (platform) or `microapps/` (product).
2. Add only the files it needs from the anatomy above.
3. Register its router in `main.py` and its commands, if any, in `cli.py`.
4. Import its `models.py` in `app/models.py`, then `uv run alembic revision --autogenerate -m "..."`.
5. Add tests under `tests/` mirroring the folder, including a cross-workspace access test.
6. For a micro-app, write `manifest.py` (`app.chatbot.manifests.Manifest`: tools with typed input and output, channels, minimum identity level, confirmation) and add its `MANIFEST` to `app/microapps/manifests.py`. The chatbot registry picks it up; the chatbot code does not change.
