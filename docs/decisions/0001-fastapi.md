# ADR-0001: FastAPI as the HTTP framework

- Status: Accepted
- Date: 2026-12-14

## Context

The backend must stream responses (SSE), call LLM providers and external APIs concurrently, and publish an OpenAPI contract consumed by Dart and TypeScript clients. Flask was also considered.

## Decision

Use FastAPI on an ASGI server.

## Alternatives

- **Flask:** smaller and explicit, but WSGI-based. Async views run a separate event loop per request in a thread, which is a poor fit for streaming and many concurrent I/O-bound calls.
- **Django:** more built-in features than needed; not chosen for its batteries alone.

## Consequences

- Native async, Pydantic validation, and generated OpenAPI.
- Business logic lives in each module's `service.py`, not in route handlers ([ADR-0006](0006-modular-monolith-without-layers.md)). Dependencies are passed explicitly.
- SQLAlchemy runs in async mode ([ADR-0007](0007-backend-tooling.md)).
