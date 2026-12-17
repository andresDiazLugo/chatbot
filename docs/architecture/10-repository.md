# Repository structure

Monorepo ([ADR-0005](../decisions/0005-monorepo.md)). Directories are created when work starts on them, never in advance.

```text
.
├── AGENTS.md              # rules for agents and contributors
├── README.md              # product idea and entry point
├── docker-compose.yml     # local services (PostgreSQL)
├── docs/
│   ├── architecture/      # one topic per file
│   ├── decisions/         # ADRs + open decisions register
│   └── roadmap.md
├── backend/               # FastAPI backend (see backend/README.md)
├── contracts/             # generated API contracts for the frontends (OpenAPI + event schemas)
├── user-app/              # Flutter user app (owned by the frontend developer)
├── frontend/
│   ├── dashboard-app/     # React organization dashboard (FSD)
│   ├── admin-app/         # React platform administration dashboard (future)
│   └── shared/            # Shared frontend UI, API, config, and utilities
└── user-app/              # Flutter user application
```

## Backend

```text
backend/
├── pyproject.toml         # dependencies and tool configuration
├── alembic.ini
├── migrations/            # Alembic migrations
├── src/app/
│   ├── main.py            # creates the app and registers every module's router
│   ├── config.py          # settings validated at startup
│   ├── shared/            # business-free building blocks, usable by everyone
│   ├── chatbot/           # product core: chatbots, channels, router, agents, tool runtime (step 1)
│   ├── modules/           # platform capabilities (auth, workspaces, connectors, ...)
│   └── microapps/         # product micro-apps (appointments, finance, ...)
└── tests/                 # mirrors src/app
```

`chatbot/` is created in MVP step 1 and `workers/` (job queue consumers) in step 2.

## Anatomy of a module

The same shape for platform modules and micro-apps ([ADR-0006](../decisions/0006-modular-monolith-without-layers.md)):

```text
appointments/
├── router.py       # HTTP endpoints
├── schemas.py      # HTTP request/response models
├── service.py      # business logic
├── repository.py   # database queries (extends shared BaseRepository)
├── models.py       # SQLAlchemy tables
├── contract.py     # PUBLIC: typed functions other modules may call
├── events.py       # PUBLIC: typed events this module publishes
└── manifest.py     # PUBLIC, micro-apps only: tools and agent the chatbot can use
```

Only `contract.py`, `events.py`, and `manifest.py` are public. Create a file when the module needs it; a module without endpoints has no `router.py`. A large module may group files into sub-folders by feature.
