# API contracts

What the backend offers to the frontends, as files. **Generated from the code, never edited by hand** ([ADR-0013](../docs/decisions/0013-generated-api-contracts.md)).

| File | What it is |
|---|---|
| `openapi.json` | Every HTTP route: paths, methods, request and response bodies, status codes. Operation ids are `<tag>-<function>`. |
| `events/*.schema.json` | The JSON Schema of each streamed message (server-sent events now). OpenAPI cannot describe a stream, so each stream has its own file. |

The request body of each route is in `components.schemas` too. When a response publishes a model with the same name but a slightly different schema, the request side is named `<Model>-Input` (for example `ChatbotConfig-Input`), the same convention FastAPI uses.

## For the backend

After changing a route, a model or a streamed message:

```bash
make contracts        # or, in backend/: uv run python -m app.cli export-contracts
```

Commit the result with the change. The backend tests fail while the files are out of date, and `export-contracts --check` does the same check without writing.

## For the frontends

Generate your types and client from these files, and use only those. Never write a request or response type, a path or an event shape by hand. If something you need is not here, ask the backend to add it.

Pick the generator that suits each app; for example `openapi-typescript` and `json-schema-to-typescript` for the dashboard, and an OpenAPI generator for Dart for the Flutter app. The files are committed, so nothing here needs Python or the backend running.

A server-sent event arrives as `event: <name>` and one `data:` line with JSON. In `events/knowledge-analysis.schema.json`, each branch of `oneOf` is one event: `name` is the event and `data` is the JSON on the `data:` line.
