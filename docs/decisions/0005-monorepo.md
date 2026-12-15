# ADR-0005: Monorepo

- Status: Accepted
- Date: 2026-12-14

## Context

The product has a Python backend, a Flutter user app, and a React dashboard, all sharing one OpenAPI contract.

## Decision

One repository with top-level `backend/`, `user-app/`, and `admin-app/`, plus `docs/` and `infra/`. Each application keeps its own toolchain and may have its own `AGENTS.md`.

## Consequences

- API changes and client regeneration land in one change.
- CI runs per path so a frontend change does not run backend checks and vice versa.
- Ownership is per directory: backend is the primary focus; frontend applications are worked on separately.
