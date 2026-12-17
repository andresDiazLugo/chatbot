# Decisions

Any change to a foundational decision is recorded here as a short Architecture Decision Record (ADR): context, decision, alternatives, consequences. Number them sequentially (`NNNN-short-title.md`).

## Records

| ADR | Title | Status |
|---|---|---|
| [0001](0001-fastapi.md) | FastAPI as the HTTP framework | Accepted |
| [0002](0002-postgres-first-infrastructure.md) | PostgreSQL-first infrastructure | Accepted |
| [0003](0003-identity-provider.md) | Identity provider | Superseded by 0010 |
| [0004](0004-whatsapp-mvp-channel.md) | WhatsApp as the MVP channel | Accepted (MVP) |
| [0005](0005-monorepo.md) | Monorepo | Accepted |
| [0006](0006-modular-monolith-without-layers.md) | Modular monolith without layers | Accepted |
| [0007](0007-backend-tooling.md) | Backend tooling | Accepted |
| [0008](0008-chatbot-platform-core.md) | The chatbot is the product core | Accepted |
| [0009](0009-llm-provider.md) | OpenAI as the LLM provider | Accepted |
| [0010](0010-own-authentication.md) | Our own authentication in the backend | Accepted |
| [0011](0011-web-chat-widget.md) | The embeddable web chat widget | Accepted |
| [0012](0012-page-knowledge.md) | Page knowledge: extracted by a model, approved by a person, found by topic | Accepted |
| [0013](0013-generated-api-contracts.md) | Generated API contracts the frontends consume | Accepted |

## Open decisions register

| Topic | Current position | What must be decided |
|---|---|---|
| MVP hosting | API, dashboard and Flutter web must share one registrable domain ([ADR-0010](0010-own-authentication.md)). Own VPS is busy. Candidates: Supabase free (database) + AWS free plan EC2 (6 months) or Oracle Cloud Always Free (backend). Neon free rejected (no LISTEN/NOTIFY, scale-to-zero) | Where FastAPI, the worker, and PostgreSQL run for the MVP |
| WhatsApp commercial use | Business bots per tenant; risk lowered by [ADR-0008](0008-chatbot-platform-core.md) | Re-check Meta terms before launch; per-tenant numbers need Meta Tech Provider onboarding |
| Micro-app manifest format | Decided in principle: `manifest.py` + registry ([ADR-0008](0008-chatbot-platform-core.md)) | Exact fields, defined with the first micro-app in MVP step 2 |
| MVP micro-apps | Appointments and finance ([roadmap](../roadmap.md), step 2) | Detailed scope at the start of step 2 |
| Entity-relationship model | Proposed in [06-data-model.md](../architecture/06-data-model.md) | Team review before the first migration; open questions listed there |
| Configurable tools | Core; simple HTTP tools in MVP step 4 | Multi-step execution plans; MCP compatibility |
| LLM cost control | Provider decided: OpenAI, `gpt-6-luna` ([ADR-0009](0009-llm-provider.md)); usage recorded per execution | Per-workspace budgets and limits |
| Evaluation | Not defined | Regression evals for prompts and graphs before publishing an assistant version |
| Privacy and retention | Not defined | Data sent to LLM providers, retention, erasure vs audit logs |
| Workspace ownership | Owner role proposed | Ownership transfer, deletion, and recovery rules |
| Workspace member limits | Plan-based limits preferred | Seat counting per role |
| Custom roles | Predefined permission-based roles first | Whether custom roles are needed in MVP |
| Resource-level authorization | RBAC described | Policy interface for resource conditions (e.g. advisor sees only assigned conversations) |
| Teams and advisor routing | Future extension | Whether the first release needs queues and availability |
| MFA and social login | Not in the first auth release ([ADR-0010](0010-own-authentication.md)) | TOTP, passkeys, Google login: when and in what order |
| Contact identity verification | `ANONYMOUS`, `DECLARED`, `VERIFIED` levels per chatbot | Tenant token format (shared-secret JWT/HMAC vs JWKS); anonymous contact retention |
| LangGraph persistence | PostgreSQL checkpointer | Graph versioning and checkpoint retention |
| Tenant isolation in the database | Application scoping mandatory | Enable PostgreSQL RLS from the first migration (recommended) |
| Billing | Separate entitlements from memberships | Plans, usage limits, seats, billing provider |
| Voice | Future channel | Do not implement in initial skeleton |
