# ADR-0002: PostgreSQL-first infrastructure

- Status: Accepted
- Date: 2026-12-14

## Context

The original baseline planned PostgreSQL, Redis, a job broker (Taskiq or Celery), and workers from day one. The team is two developers building a pilot used only by themselves. Every extra service adds operation, cost, and failure modes.

## Decision

PostgreSQL is the only stateful service for the pilot:

- Job queue: a PostgreSQL-backed queue (candidate `procrastinate`; confirm in Milestone 0).
- Locks: advisory locks / `FOR UPDATE SKIP LOCKED`.
- Live events to SSE: `LISTEN/NOTIFY`, recovered from the durable event table.
- Events and jobs created together with state changes in one transaction (transactional outbox).

## Alternatives

- **Redis + Taskiq/Celery:** mature and fast, but a second stateful service and a dual-write problem between database and broker.

## Consequences

- One service to back up, monitor, and run locally.
- Jobs and state changes are atomic by construction.
- PostgreSQL carries more load. Introduce Redis only when a metric shows the need, recorded in a new ADR.
