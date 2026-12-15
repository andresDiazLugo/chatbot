# ADR-0006: Modular monolith without layers

- Status: Accepted
- Date: 2026-12-15

## Context

The team wants a backend that any developer can open and follow without first learning an architectural style. Strict layered or hexagonal architectures (ports, adapters, one-way dependency rules between layers) were explicitly rejected: they add indirection and get in the way as the codebase grows.

What the team does want:

- Each module has one responsibility and owns its data. Auth handles auth; it knows a user exists, not what finance does.
- Modules know other modules exist, not how they work inside.
- Modules still collaborate (a completed appointment can become income in finance).
- Strong, explicit contracts: every input and output is typed and validated.

## Decision

The backend is a modular monolith built from four kinds of packages:

| Package | What lives there | Who may use it |
|---|---|---|
| `app/shared/` | Business-free building blocks: database session, base repository, contract and event base classes, validation helpers, errors | Everyone |
| `app/modules/` | Platform capabilities: auth, workspaces, connectors, notifications, ... | Micro-apps and other modules, through their contract |
| `app/microapps/` | Product micro-apps: appointments, finance, ... | Other micro-apps, through their contract or events; the chatbot, through their manifest |
| `app/chatbot/` | The product core: chatbots, channels, router, agents, tool runtime ([ADR-0008](0008-chatbot-platform-core.md)) | Nobody imports it except `main.py` |

### Rules

1. **A module's inside is private.** Its router, service, repository, and models are not imported by other modules. Public files: `contract.py`, `events.py`, and for micro-apps `manifest.py`.
2. **Modules talk in two ways only:**
   - **Contract** (`contract.py`): typed functions with typed input and output models, for "I need this now" (query or command).
   - **Events** (`events.py`): typed facts published after something happened, for "this happened; whoever cares can react". The publisher never knows who listens.
3. **Platform modules never import micro-apps.** Auth does not know finance exists. Micro-apps may use platform modules and each other. The chatbot is the only package that knows every micro-app, and only through each micro-app's `manifest.py` ([ADR-0008](0008-chatbot-platform-core.md)).
4. **No shared tables across modules.** No joins or ORM relationships between two modules' tables. Reference other modules' records by ID. The only shared keys are `workspace_id` and `user_id`.
5. **No internal layer rules.** Inside a module, files call each other as needed. The usual files are `router.py`, `service.py`, `repository.py`, `models.py`, `schemas.py`, `contract.py`, `events.py`, and for micro-apps `manifest.py`; a large module may split into sub-folders by feature.
6. **Contracts are strict.** Contract and event models are Pydantic models that forbid unknown fields and are immutable. The code base is type-checked in strict mode.

### Example

```text
appointments  --publishes-->  AppointmentCompleted(workspace_id, appointment_id, amount, ...)
finance       --subscribes--> records income, only if finance is enabled in that workspace
```

Appointments does not call finance and does not know it exists.

## Alternatives

- **Hexagonal / clean architecture:** strong isolation, but more files and indirection per feature. Rejected by the team.
- **Plain layered app (routers/, services/, models/ at the top level):** simple at first, but every feature is spread across the whole tree and modules end up coupled.

## Consequences

- A feature is read and changed inside one folder.
- Cross-module side effects are explicit (events) and testable without the other module.
- Business side effects never depend on an LLM: agents converse, code executes.
- Events that cause side effects in another module must be delivered durably (transactional outbox, [ADR-0002](0002-postgres-first-infrastructure.md)). The in-process event bus is only the first step and is replaced for cross-module delivery when the first such event is implemented.
- Rules 1, 3, and 4 are enforced by an import linter in CI once a second module exists.
