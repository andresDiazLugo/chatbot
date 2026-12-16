# Technology direction

## Current technology direction

| Area | Current direction | Status | Record |
|---|---|---|---|
| Backend API | Python | DECIDED | — |
| API framework | FastAPI (ASGI) | DECIDED | [ADR-0001](../decisions/0001-fastapi.md) |
| Conversational orchestration | LangGraph, behind an application port | DECIDED | — |
| Primary database | PostgreSQL | DECIDED | — |
| Background jobs | PostgreSQL-backed queue; no separate broker | DECIDED | [ADR-0002](../decisions/0002-postgres-first-infrastructure.md) |
| Cache / coordination / pub-sub | PostgreSQL first (`LISTEN/NOTIFY`, advisory locks); Redis only when a measured need appears | DECIDED | [ADR-0002](../decisions/0002-postgres-first-infrastructure.md) |
| ORM / migrations | SQLAlchemy + Alembic | RECOMMENDED | — |
| Authentication | Built in the backend: email and password, Argon2id, revocable sessions in PostgreSQL | DECIDED | [ADR-0010](../decisions/0010-own-authentication.md) |
| MVP channel | One WhatsApp Business number owned by the team | DECIDED | [ADR-0004](../decisions/0004-whatsapp-mvp-channel.md) |
| Repository layout | Monorepo: backend, user app, admin dashboard | DECIDED | [ADR-0005](../decisions/0005-monorepo.md) |
| Frontend user application | Flutter (Web/PWA first, mobile later) | DIRECTION | — |
| Organization dashboard | React 19, Vite, FSD | DECIDED | — |
| Platform admin dashboard | React | DIRECTION | — |
| Organization dashboard styling | Tailwind CSS + shadcn/ui | DECIDED | — |
| Organization dashboard routing | React Router | DECIDED | — |
| Organization dashboard client state | Zustand | DECIDED | — |
| Organization dashboard server state | TanStack Query + Axios | DECIDED | — |
| Organization dashboard forms | React Hook Form | DECIDED | — |
| API contracts | OpenAPI; generated clients for Dart and TypeScript | RECOMMENDED | — |
| Deployment | Docker-based; hosting for the MVP still open | OPEN | — |
| Observability | OpenTelemetry plus domain execution events | RECOMMENDED | — |

Constraint for every tooling choice: **open source and free to self-host**. No paid services are required to run the MVP.

### Framework notes

- FastAPI was chosen for native ASGI support: concurrent LLM calls, SSE streaming, and async I/O without running a separate event loop per request (which is how Flask executes async views on WSGI).
- Routers only translate HTTP into calls to the module's service; business rules live in `service.py` ([ADR-0006](../decisions/0006-modular-monolith-without-layers.md)).

### Initial deployment shape

Start with a modular backend application and separately deployable frontend applications. Background workers run as separate processes from the same codebase.

Do not split the backend into microservices at the skeleton stage.

## Persistence, coordination, and background jobs

### PostgreSQL

Primary source of truth for:

- Users/application profile references.
- Workspaces and memberships.
- Business/domain data.
- Contacts, conversations, and messages.
- Tool and connection configuration.
- Secret ciphertext and wrapped keys.
- Execution history and audit records.
- Job queue state.

Use transactions for multi-record state transitions and sensitive operations.

### Transactional outbox

Any operation that changes state **and** must emit an event or schedule a job writes both in the same database transaction (outbox row or queued job). Never commit the state and then publish to another system as a second, independent step: a crash between the two leaves them inconsistent.

### LangGraph persistence

Use a PostgreSQL-backed LangGraph checkpointer for graph state and resumability.

- `conversation_messages` is the authoritative conversation history. Checkpoints are resumable execution state, not history.
- Graph changes must be versioned so an old checkpoint is never resumed against an incompatible graph.
- Define a retention policy for checkpoints; they grow quickly.

### Coordination without Redis

Initial approach:

- Locks: PostgreSQL advisory locks or `SELECT ... FOR UPDATE SKIP LOCKED`.
- Live fan-out (SSE): `LISTEN/NOTIFY`, with the durable event table as the recovery source.
- Rate limiting: in-process or table-based until load requires otherwise.

Introduce Redis only when a metric shows PostgreSQL cannot serve one of these workloads, and record it in an ADR. Never make Redis the only durable source of business data.

### Background jobs

Use a PostgreSQL-backed job queue (candidate: `procrastinate`, async-native; confirm in Milestone 0).

Use workers for:

- Outbound channel messages and notifications.
- Reminders and scheduled tasks.
- External synchronization.
- File processing.
- Long-running operations.
- Retryable integrations.

Jobs must be idempotent where duplicate execution could cause harm. Carry workspace context, validate permissions/purpose, and never place secrets in job payloads.
