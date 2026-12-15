# Overview

> Part of the architecture baseline. Start at [AGENTS.md](../../AGENTS.md).

## Product vision

Build a modular, multi-tenant **chatbot platform with micro-apps** ([ADR-0008](../decisions/0008-chatbot-platform-core.md)). Tenants create chatbots, choose which micro-apps and tools each one can use, and publish them on messaging channels, an embeddable web chat, or an API.

The chatbot is the core. Micro-apps are the capabilities it can use, and tenants can add their own APIs as tools. The platform combines:

- A conversational experience powered by an orchestration engine.
- Traditional visual interfaces for managing and using micro-applications.
- Configurable integrations with external APIs and legacy systems.
- Human handoff when an automated assistant should stop and a real person should take over.
- Operational observability for conversations, decisions, tools, and executions.
- Multiple workspaces per account, each with isolated data, members, configuration, assistants, connections, and enabled micro-apps.

Examples of possible micro-applications include scheduling, reminders, personal or business finance, customer management, documents, and other modules added over time.

The product should support different workspace types such as `PERSONAL`, `BUSINESS`, or any custom name chosen by the owner. A workspace type is descriptive/configurational; it must not be used as a security boundary.

### Product principles

1. **Modular monolith first.** Do not introduce microservices without a demonstrated operational or scaling need.
2. **Business logic independent from AI orchestration.** LangGraph must not become the source of truth for domain rules.
3. **One capability, multiple channels.** The same business operations and tools should be reusable from chat, visual UI, voice, automations, and future integrations.
4. **Deterministic when possible.** Avoid calling an LLM for greetings, simple commands, known states, or other cases that can be safely handled by deterministic logic.
5. **Tenant isolation by design.** Workspace boundaries must be enforced by the backend, not merely by frontend filtering or prompts.
6. **Security over convenience.** Credentials, authorization, and sensitive operations must be controlled by application code, not delegated to the LLM.
7. **Observable, not opaque.** Every relevant execution should produce structured events and traces that can be inspected without exposing private chain-of-thought.
8. **Avoid premature complexity.** Build extension points where needed, but do not implement speculative infrastructure before a real use case requires it.

## Architecture overview

```text
                    ┌──────────────────────────┐
                    │       Flutter App        │
                    │   Web / PWA / Mobile     │
                    └────────────┬─────────────┘
                                 │
                    ┌────────────▼─────────────┐
                    │       Backend API        │
                    │ Auth / Workspace / API   │
                    └───────┬─────────┬────────┘
                            │         │
             ┌──────────────▼─┐     ┌─▼────────────────┐
             │ Domain Modules │     │ Conversation API │
             │ Micro-apps     │     │ Messages / Stream│
             └───────┬────────┘     └────────┬─────────┘
                     │                       │
                     │             ┌─────────▼─────────┐
                     │             │ Conversation Engine│
                     │             │ Router + LangGraph │
                     │             └─────────┬─────────┘
                     │                       │
             ┌───────▼───────────────────────▼─────────┐
             │       Shared Application Services      │
             │ Tool Registry / Execution / Vault      │
             │ Human Handoff / Events / Permissions    │
             └───────────────┬─────────────────────────┘
                             │
                ┌────────────▼────────────┐
                │ PostgreSQL              │
                │ Data + queue + events   │
                └─────────────────────────┘

                    ┌──────────────────────────┐
                    │      React Admin         │
                    │ Workspace / Platform     │
                    │ Configuration / Inspector│
                    └──────────────────────────┘
```

This is a conceptual diagram, not a requirement to implement every box as a separate package or service.

### Architectural boundaries

The backend is a modular monolith **without layers** ([ADR-0006](../decisions/0006-modular-monolith-without-layers.md)):

- **`shared/`**: business-free building blocks anyone can use (database, base repository, contracts, events).
- **`modules/`**: platform capabilities (auth, workspaces, connectors, notifications).
- **`microapps/`**: product micro-apps (appointments, finance, ...).
- **`chatbot/`**: the product core: chatbots, channels, deterministic router, LangGraph supervisor, and tool runtime. It knows every micro-app through its manifest.

Modules keep their inside private and talk only through typed contracts (`contract.py`) and events (`events.py`). Platform modules never import micro-apps. Agents converse; code executes: business side effects are never left to an LLM.

## Final guiding rule

Build a platform that can grow without making the first version unnecessarily complex.

The most important foundations to get right early are:

1. Workspace isolation.
2. Membership and authorization.
3. Separation of domain logic from frameworks and AI orchestration.
4. Safe configurable integrations and secret management.
5. A reusable conversation/tool runtime.
6. Structured execution events and observability.

Everything else should evolve through validated product needs, small vertical slices, and explicit architecture decisions.
