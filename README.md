# MicroHub (working name)

A chatbot platform with micro-apps. In the spirit of ManyChat, but more capable: each chatbot is orchestrated by AI agents and can actually do things (book appointments, record income, call the tenant's own APIs).

## The idea

A **tenant** (a company with several departments, a professional, or an individual) creates **chatbots**, gives them instructions, chooses which micro-apps and tools each one can use, and publishes them where their customers are:

- **Messaging channels** such as WhatsApp.
- **An embeddable web chat**: one script tag on any website.
- **An API**, for tenants who build their own interface.

Inside, each chatbot works like a building full of offices. Each office has one job: one handles appointments, another finances, another sales, another HR. You don't walk around looking for the right office: you talk to the **receptionist** (the chatbot's supervisor agent), who understands what you need and takes you to the office that can solve it.

- "Compare my expenses this month with last month" goes to **finance**.
- "Book an interview with Ana tomorrow at 10 and send her a Meet link" goes to **appointments**, which uses the Google Calendar **connector**.

Offices also work together without knowing each other's internals. When a barber completes an appointment, the appointments office announces it; if finance is enabled, it records the income.

Tenants can also plug in their own systems: a barber with his own API registers it once and its operations become tools the chatbot can use.

Each user can have several **workspaces** (a company, a business, a personal space), each with its own data, members, chatbots, and enabled micro-apps. Plans limit how many chatbots, channels, and messages a workspace has.

## MVP scope

Two developers as the only users, in four steps ([roadmap](docs/roadmap.md)):

1. Chatbot core + WhatsApp, on a number owned by the team.
2. Appointments and finance micro-apps.
3. Embeddable web chat (and the API channel).
4. Dynamic HTTP tools for the tenant's own APIs.

## Stack

| Part | Technology |
|---|---|
| Backend | Python 3.13, FastAPI, SQLAlchemy (async), Alembic |
| Orchestration | LangGraph: per chatbot, a supervisor agent plus one specialist agent per micro-app |
| Database | PostgreSQL (also job queue and events, no Redis) |
| User app | Flutter (decided by the frontend developer) |
| Organization dashboard | React 19, Vite, Tailwind CSS, shadcn/ui, React Router, Zustand, TanStack Query, Axios |
| Platform admin dashboard | React (planned separately) |

Everything is open source and free to self-host.

## Run everything

One command from the repository root starts PostgreSQL and Mailpit (Docker), the API and the dashboard. Ctrl+C stops the API and the dashboard; the Docker services keep running.

| Your system | Command |
|---|---|
| macOS, Linux | `make dev` |
| Windows (PowerShell) | `.\scripts\dev.ps1` |

You need [Docker](https://docs.docker.com/get-docker/), [uv](https://docs.astral.sh/uv/) and [pnpm](https://pnpm.io/installation) (with Node.js). The first time, create the backend configuration with `cd backend && uv run python -m app.cli setup`; the command stops and tells you if `backend/.env` is missing. The dashboard installs its dependencies on the first run.

| What | Where |
|---|---|
| API and its docs | <http://localhost:8000>, <http://localhost:8000/docs> |
| Dashboard | <http://localhost:5173> (it talks to the API through `VITE_API_URL`, set by the command) |
| Emails caught in development | <http://localhost:8025> |

Other commands: `make db` (only Docker services), `make stop` (stop them), `make backend`, `make dashboard`, `make help`. To use another API port: `make dev API_PORT=8001` or `.\scripts\dev.ps1 -ApiPort 8001` (the dashboard only accepts calls from the origins in `WEB_ORIGINS`, so keep its port at 5173).

## Repository

| Path | Contents |
|---|---|
| [`backend/`](backend/README.md) | API, modules, micro-apps. **Start here.** |
| `user-app/` | Flutter user application (not created yet) |
| [`frontend/dashboard-app/`](frontend/dashboard-app/) | Organization dashboard (React, FSD) |
| [`frontend/admin-app/`](frontend/admin-app/) | Platform admin dashboard (planned separately) |
| [`frontend/shared/`](frontend/shared/) | Shared frontend UI, API, config, and utilities |
| [`docs/architecture/`](docs/architecture/00-overview.md) | Architecture, one topic per file |
| [`docs/decisions/`](docs/decisions/README.md) | Decisions (ADRs) and open questions |
| [`docs/roadmap.md`](docs/roadmap.md) | Milestones |
| [`AGENTS.md`](AGENTS.md) | Rules for contributors and AI coding agents |
| [`DESIGN.md`](DESIGN.md) | Shared frontend visual design system and UI guidelines |
| [`skills/`](skills/README.md) | Repository development skills and when to apply them |
| [`GIT_POLICY.md`](GIT_POLICY.md) | Issues, branches, commits, pull requests, versions |

Status: architecture baseline and backend skeleton.
