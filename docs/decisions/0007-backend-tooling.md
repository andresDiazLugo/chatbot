# ADR-0007: Backend tooling

- Status: Accepted (revisit freely before the first feature lands)
- Date: 2026-12-15

## Decision

| Concern | Tool |
|---|---|
| Python | 3.13 |
| Package and environment manager | `uv` |
| Lint and format | `ruff` |
| Type checking | `mypy --strict` with the Pydantic plugin |
| Tests | `pytest` + `pytest-asyncio`, HTTP through `httpx.ASGITransport` |
| Settings | `pydantic-settings`, validated at startup |
| Database access | SQLAlchemy 2 (async) + `asyncpg` |
| Migrations | Alembic |
| Local database | PostgreSQL in Docker Compose |

All open source and free.

## Why

- `uv` is a single fast tool for Python versions, virtual environments, and locking.
- `ruff` replaces several linters and the formatter with one tool.
- `mypy --strict` plus Pydantic makes contracts enforceable: the team requires typed input and output everywhere ([ADR-0006](0006-modular-monolith-without-layers.md)).
- Async SQLAlchemy matches FastAPI and LangGraph's async execution ([ADR-0001](0001-fastapi.md)).

## Consequences

- Every function signature is typed; `Any` needs a reason.
- The commands are listed in `backend/README.md` and `AGENTS.md`.
