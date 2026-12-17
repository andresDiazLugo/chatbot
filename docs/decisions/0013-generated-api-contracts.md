# ADR-0013: Generated API contracts

- Status: Accepted
- Date: 2026-12-16

## Context

The backend and the frontends (the React dashboard, the Flutter app) live in one repository but are written by different people. Request and response types written by hand on each side drift apart, and a drift is found only when a screen breaks. [The architecture](../architecture/09-frontend.md) already asks for OpenAPI and generated clients; what was missing was where the contract lives, who writes it and how it is kept honest.

## Decision

- **The backend generates the contract; nobody writes it.** `contracts/openapi.json` is the application's OpenAPI. The JSON Schema of every streamed message (server-sent events now, WebSockets if they come) goes in `contracts/events/`, because OpenAPI cannot describe a stream. Both come from the Pydantic models the backend already uses, so they cannot disagree with the code.
- **The files are committed.** The frontend developer needs no Python to read them, and a pull request shows exactly how the contract changed.
- **A test keeps them current.** The backend's unit tests regenerate the files in memory and fail when they differ from the committed ones, naming the command to run. The backend workflow also runs on changes under `contracts/`.
- **Stable operation ids.** Each operation is `<tag>-<function>` (for example `knowledge-analyze_page`), so generated clients get short, stable method names instead of names built from the path.
- **Streamed events are built through their models.** The service creates each event with its model, so what is sent and what is published cannot diverge, and a test validates every event the analysis emits against the schema.
- **Rules for agents and people** are in [AGENTS.md](../../AGENTS.md): the backend regenerates in the same pull request, and the frontends use only types generated from `contracts/`.

## Alternatives

- **A hand-written `contracts/` or `types/` folder:** the same drift as before, with one more file to forget.
- **Generating the clients in the backend:** it would tie the backend to the frontends' tools and runtimes (Dart, TypeScript) and to Java-based generators. Each frontend picks its own generator and runs it from the shared files.
- **Not committing the files and generating them in CI:** the frontend developer could not see or use a change before it is merged.

## Consequences

- Every API change touches `contracts/` in the same pull request. It is a mechanical `make contracts`.
- Renaming a route function is a breaking change for generated clients, because it changes the operation id.
- Routes that read their JSON body by hand declare it with `openapi_extra=json_body(Model)` (in `chatbot/request_body.py`), and a test fails when a route that takes a body does not.
- Errors are not yet described in the OpenAPI (the handlers build their own bodies); the shape is `{"error": {"code", "message"}}` everywhere. Declaring it per route can come when a client needs it.
