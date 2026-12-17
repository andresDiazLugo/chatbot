# Roadmap

Build in vertical slices. Each step ends with something the two of us can use end to end, on WhatsApp or the web, before the next step starts.

## Milestone 0: foundational decisions

- [x] HTTP framework: FastAPI ([ADR-0001](decisions/0001-fastapi.md)).
- [x] Background jobs and coordination: PostgreSQL only ([ADR-0002](decisions/0002-postgres-first-infrastructure.md)).
- [x] Repository: monorepo ([ADR-0005](decisions/0005-monorepo.md)).
- [x] Architecture: modular monolith without layers ([ADR-0006](decisions/0006-modular-monolith-without-layers.md)).
- [x] Backend tooling ([ADR-0007](decisions/0007-backend-tooling.md)).
- [x] Product core: the chatbot platform ([ADR-0008](decisions/0008-chatbot-platform-core.md)).
- [ ] MVP hosting (open; see the [decisions register](decisions/README.md)).
- [ ] Authentication in the backend, when the first login screen is needed ([ADR-0010](decisions/0010-own-authentication.md)).

## Milestone 1: runnable backend skeleton

- [x] Backend boots locally; settings validated at startup.
- [x] Health endpoints (`/health/live`, `/health/ready`).
- [x] Docker Compose PostgreSQL for local development.
- [x] Shared building blocks: contracts, events, database, workspace-scoped repository.
- [ ] Integration tests run against the Docker database.
- [ ] First Alembic migration applied.
- [ ] Structured logging with redaction.
- [ ] CI: lint, type check, tests.

## MVP

Two developers as the only users. Chatbots are configured through the backend API (OpenAPI docs) or seed data until the dashboard exists; the frontend developer builds the user app and dashboard in parallel.

**Order of work (changed 2026-12-16).** The embeddable web chat is the priority channel, so step 3 comes right after step 1, then step 2, then step 4. Step numbers stay as they are so links keep working. The live WhatsApp test with a Meta number moves to the very end: the WhatsApp channel is built, but connecting it is the last channel to be put in front of people.

### Step 1: chatbot core + WhatsApp

Outcome: we write to our WhatsApp number and a configured chatbot answers.

- Workspaces and members (single workspace is enough to start).
- Chatbots with versioned configuration and publishing.
- Channel resolution: incoming message → channel → chatbot → workspace.
- WhatsApp channel: verified webhook, idempotent message intake, outbound sending.
- Contacts and identities (`VERIFIED` by phone number on WhatsApp).
- Conversations and messages.
- Deterministic router (greetings, commands, known states).
- LangGraph supervisor with a model adapter; checkpoint persistence.
- Micro-app manifest and registry, with no micro-apps yet.
- Executions and execution events recorded; token usage stored.
- Plan limits checked when creating chatbots and channels.

### Step 2: appointments and finance micro-apps

Outcome: from WhatsApp we book, confirm, and complete an appointment, and see the income in finance.

- Appointments: booking types with confirmation modes, resources, availability, exclusion constraint against double booking, status history.
- Reminders and customer confirmation through scheduled notifications (job queue).
- Finance: accounts, categories, transactions; idempotent income from `AppointmentCompleted`.
- Transactional outbox and worker for cross-module events.
- Both micro-apps exposed to the chatbot through their manifests.
- Google Calendar / Meet connector for appointments (Google app in testing mode).

### Step 3: embeddable web chat (in progress)

Outcome: a script tag on any test page talks to the same chatbot, with the look and behavior the tenant chose. Designed in two projects: the [widget channel](superpowers/specs/2026-12-16-web-chat-widget-design.md), then page knowledge (an AI analyzer that fills the per-page context).

- [x] `WEB_WIDGET` channel: public key, allowed origins, rate and size limits; public API, admin API and the `widget/` script ([ADR-0011](decisions/0011-web-chat-widget.md)). Try it locally with the [backend README](../backend/README.md#4b-optional-the-web-chat-widget).
- [x] Page knowledge: an AI analyzer reads a page, the tenant reviews and approves what it learned, and the chatbot finds it by topic with a `knowledge.search` tool ([design](superpowers/specs/2026-12-16-page-knowledge-design.md), [ADR-0012](decisions/0012-page-knowledge.md)). Try it with the [backend README](../backend/README.md#4c-optional-page-knowledge).
- Streaming responses (SSE).
- Identity policy: `ANONYMOUS`, `DECLARED`, and `VERIFIED` through a tenant-signed token.
- `API` channel with hashed API keys for tenants who build their own interface.

### Step 4: dynamic HTTP tools

Outcome: we register an external test API as a tool and the chatbot uses it.

- Connection groups with authentication types (API key, static bearer, rotating bearer, OAuth2 client credentials).
- Tool definitions with typed input and output (JSON Schema) and request mapping.
- Safe HTTP runtime: allowed hosts, SSRF protections, timeouts, size limits, sanitized logging.
- Identity-level and confirmation checks before execution.
- Tool executions recorded next to micro-app tools.

## After the MVP

- Login, user app (Flutter), and dashboard (React) for tenants.
- Human handoff and advisor workflow.
- Execution Inspector with live SSE timeline.
- More messaging channels; per-tenant WhatsApp numbers (Meta Tech Provider onboarding).
- Multi-step tool execution plans.
- Billing on top of plan limits and usage metering.
- Evaluation suite for chatbot versions before publishing.
