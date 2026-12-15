# ADR-0008: The chatbot is the product core

- Status: Accepted
- Date: 2026-12-15

## Context

Earlier documents framed the product as a personal assistant. The actual product is a **chatbot platform with micro-apps**: in the spirit of ManyChat, but more capable. Tenants (a company with several departments, a professional, or an individual) create chatbots, give them instructions, choose which micro-apps and tools each one can use, and publish them on several channels.

The chatbot must know every micro-app. Micro-apps must stay isolated from each other ([ADR-0006](0006-modular-monolith-without-layers.md)).

## Decision

### 1. Chatbot as the hub

The chatbot lives in `app/chatbot/`, next to `modules/` and `microapps/`. It owns chatbot configuration, channels, the deterministic router, the LangGraph supervisor, and the tool runtime.

### 2. Micro-apps declare themselves with a manifest

Each micro-app exposes `manifest.py`, its third public file next to `contract.py` and `events.py`. The manifest declares:

- `key` and display name.
- Tools: name, description, typed input and output, required permissions, allowed channels, whether confirmation is required.
- The specialist agent's instruction layer.
- The settings schema used in `workspace_microapps.settings`.

The chatbot builds a **registry** from all manifests. It knows every micro-app through what the micro-app declares, never through its internals. Adding a micro-app means writing its manifest; the chatbot does not change.

### 3. Three kinds of channel per chatbot

| Channel | Who uses it | Authentication |
|---|---|---|
| `API` | The tenant's own app or website, built by them | Secret API key per chatbot, stored **hashed**; only a prefix is shown after creation |
| `WHATSAPP` (and later other messaging channels) | End customers on messaging apps | The provider account/number identifies the chatbot; webhooks are signature-verified |
| `WEB_WIDGET` | Any website, through an embeddable script | **Public** key (visible in the browser, not a secret) + allowed origins + rate limits + optional identity verification |

A channel always resolves to exactly one chatbot, and a chatbot to exactly one workspace. That is how an incoming message finds its tenant.

### 4. Identity policy per chatbot

Each chatbot configures how contacts identify themselves:

| Level | How | Typical use |
|---|---|---|
| `ANONYMOUS` | Channel-generated visitor ID | Public questions (hours, prices) |
| `DECLARED` | The bot asks for phone or email | Lightweight lead capture |
| `VERIFIED` | The phone number delivered by a messaging channel, or a token signed by the tenant (JWT with a shared secret or the tenant's JWKS URL) identifying a user already logged in on the tenant's site | Booking, account-specific data |

The tenant decides which tools require which level. The backend enforces it before executing a tool.

### 5. Dynamic tools are core

Tenants can register their own APIs as tools (connection with base URL and authentication, plus tool definitions with typed input and output). Credentials for those APIs are **encrypted** (the runtime must send them); API keys we issue are **hashed** (we only verify them). Execution goes through the safe HTTP runtime ([04-integrations-and-secrets.md](../architecture/04-integrations-and-secrets.md)).

Order: simple HTTP tools first; dependent multi-step execution plans later.

### 6. Plan limits

Chatbots, channels, messages, and tools per workspace are limited by plan. Limits are data (`plan_limits`), checked by the backend, never hardcoded.

## Consequences

- WhatsApp risk drops: every chatbot is a business bot (support, bookings, sales), the use case Meta's terms keep allowing ([ADR-0004](0004-whatsapp-pilot-channel.md)).
- The "micro-app contract" open decision is resolved by the manifest.
- The web widget needs abuse protection from day one (origins, rate limits, message size limits), because its key is public.
- Tenant-verified identity requires per-chatbot signing secrets, managed through `SecretVault`.
