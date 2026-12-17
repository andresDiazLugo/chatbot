# Data model

Status: **proposed** for the MVP. Review before the first migration.

This model follows [ADR-0006](../decisions/0006-modular-monolith-without-layers.md): every table belongs to exactly one module, and modules reference each other's records **by ID only**. Real foreign keys exist only inside a module and towards the shared keys `workspaces.id` and `users.id`.

In the diagrams:

- Solid lines (`--`) are foreign keys inside a module.
- Dotted lines (`..`) are references by ID to another module (no foreign key, no join).

## 1. Ownership map

| Module | Kind | Tables | MVP |
|---|---|---|---|
| `chatbot` | core | `chatbots`, `chatbot_versions`, `chatbot_channels`, `chatbot_api_keys`, `knowledge_sources`, `knowledge_chunks` | yes (step 1) |
| `identity` | platform | `users`, `user_channel_identities` | yes |
| `workspaces` | platform | `workspaces`, `workspace_members`, `workspace_microapps` | yes |
| `plans` | platform | `plan_limits` | yes |
| `contacts` | platform | `contacts`, `contact_identities` | yes |
| `conversations` | platform | `conversations`, `messages` | yes |
| `executions` | platform | `executions`, `execution_events` | yes |
| `connectors` | platform | `connector_accounts` | yes |
| `secrets` | platform | `secrets` | yes |
| `notifications` | platform | `notifications` | yes |
| `shared` (events) | infrastructure | `outbox` | yes |
| `appointments` | micro-app | `booking_types`, `booking_resources`, `availability_rules`, `availability_exceptions`, `appointments`, `appointment_status_changes` | yes (step 2) |
| `finance` | micro-app | `finance_accounts`, `finance_categories`, `finance_transactions` | yes (step 2) |
| `integrations` | platform | `connection_groups`, `tool_definitions`, `tool_executions` | yes (step 4) |
| `handoff` | platform | `handoff_requests`, `handoff_events` | later |
| `identity` | platform | `user_passwords`, `auth_sessions`, `auth_one_time_tokens`, `auth_throttles`, `auth_events` ([ADR-0010](../decisions/0010-own-authentication.md)) | next |
| `workspaces` | platform | `workspace_invitations` | later |
| `audit` | platform | `audit_logs` | later |

MVP steps follow [the roadmap](../roadmap.md): 1 chatbot core + WhatsApp, 2 appointments and finance, 3 web widget, 4 dynamic HTTP tools.

`connectors` (the tenant's Google account, OAuth) and `integrations` (the tenant's own APIs registered as tools) are different modules.

Not modeled here, because a library owns them: LangGraph checkpoint tables and the job queue tables.

## 2. Core: chatbots and channels

A chatbot is configured in versions: the team edits a draft and publishes it. Conversations always run against a published version, so a half-edited configuration never reaches customers.

```mermaid
erDiagram
    chatbots ||--o{ chatbot_versions : "versions"
    chatbots ||--o{ chatbot_channels : "published on"
    chatbots ||--o{ chatbot_api_keys : "accessed with"

    chatbots {
        uuid id PK
        uuid workspace_id FK
        text name
        text status "DRAFT | ACTIVE | PAUSED | ARCHIVED"
        uuid published_version_id "nullable"
        timestamptz created_at
    }
    chatbot_versions {
        uuid id PK
        uuid workspace_id FK
        uuid chatbot_id FK
        int version_number
        jsonb config "prompt sections, instructions, model, enabled tools, identity policy"
        text state "DRAFT | PUBLISHED | RETIRED"
        uuid created_by_user_id "nullable"
        timestamptz published_at "nullable"
    }
    chatbot_channels {
        uuid id PK
        uuid workspace_id FK
        uuid chatbot_id FK
        text type "API | WHATSAPP | WEB_WIDGET"
        text external_account_id "nullable: WhatsApp phone number id"
        text public_key "nullable: WEB_WIDGET only, not a secret"
        text[] allowed_origins "WEB_WIDGET only"
        jsonb settings "validated per channel type"
        uuid secret_id "nullable: provider tokens, by id"
        text status "ACTIVE | DISABLED"
    }
    chatbot_api_keys {
        uuid id PK
        uuid workspace_id FK
        uuid chatbot_id FK
        text name
        text key_prefix "shown to the tenant, e.g. mh_live_ab12"
        text key_hash "never the key itself"
        timestamptz last_used_at "nullable"
        timestamptz expires_at "nullable"
        timestamptz revoked_at "nullable"
    }
    plan_limits {
        text plan_key PK
        text limit_key PK "chatbots | channels | monthly_messages | tools"
        bigint limit_value
    }
```

`chatbot_versions.config` is validated by a Pydantic model and contains:

- Instruction layers for this chatbot (workspace and platform layers are added at runtime).
- Model settings.
- Enabled capabilities: micro-app tools by manifest name (`appointments.book`) and custom tools by `tool_definitions.id`.
- Identity policy: which identity level each capability requires, and whether anonymous contacts are allowed.

Key constraints:

- `chatbot_versions`: unique `(chatbot_id, version_number)`; at most one `PUBLISHED` and one `DRAFT` per chatbot (partial unique indexes). Every save creates a new version: the previous draft and the previously published version become `RETIRED` and stay as history. At most 10 versions per chatbot; the oldest `RETIRED` ones are deleted first, never the draft or the published version. `created_by_user_id` is nullable: management commands run without a user.
- `chatbot_channels`: unique `(type, external_account_id)` and unique `public_key`. Every incoming message resolves channel → chatbot → workspace through this table. Resolution is the only lookup not scoped to a workspace, because it is how the workspace is found; disabled channels do not resolve. `public_key` and `allowed_origins` are used by the web widget ([ADR-0011](../decisions/0011-web-chat-widget.md)); `secret_id` gets its foreign key when the secrets table exists.
- `chatbot_api_keys.key_hash`: unique. Issued keys are hashed because we only verify them; they cannot be shown again.
- `widget_page_rules`: per-channel ordered rules for the web widget (`channel_id`, unique `position`, `url_pattern`, `triggers`, `greeting`, `suggested_questions`, `context`, `context_source`). The first matching rule wins. `context` is never sent to the browser. Deleted with its channel.
- `knowledge_sources`: one analyzed page of a tenant's site for one chatbot (`chatbot_id`, unique `(chatbot_id, url)`, `status` `ANALYZING`/`DRAFT`/`ACTIVE`/`FAILED`, `active_revision`, `draft_revision`, `language` as a text-search configuration, `analysis_started_at` while an analysis runs, tokens and cost of the analysis). Deleted with its chatbot.
- `knowledge_chunks`: the extracted facts (`source_id`, `revision`, unique `(source_id, revision, position)`, `heading`, `text`, `search_vector` with a GIN index). A chunk is searchable only when its `revision` equals its source's `active_revision`; re-analyzing writes a new revision as a draft and approval swaps it in. Deleted with its source.
- `rate_limits`: a fixed-window attempt counter per key (`count`, `window_started_at`), used by the public widget endpoints.
- Usage against `plan_limits` is counted from `chatbots`, `chatbot_channels`, `messages`, `tool_definitions`, and `knowledge_sources`.

## 3. Platform: identity, workspaces, contacts

```mermaid
erDiagram
    users ||--o{ user_channel_identities : "reachable at"
    users ||--o{ workspace_members : "belongs to"
    workspaces ||--o{ workspace_members : "has"
    workspaces ||--o{ workspace_microapps : "enables"
    workspaces ||--o{ contacts : "owns"
    contacts ||--o{ contact_identities : "reachable at"

    users {
        uuid id PK
        text display_name
        text email "nullable, unique"
        text locale
        text timezone "IANA, e.g. America/Argentina/Buenos_Aires"
        text status "ACTIVE | SUSPENDED"
        timestamptz created_at
    }
    user_channel_identities {
        uuid id PK
        uuid user_id FK
        text channel "WHATSAPP | TELEGRAM | APP"
        text external_id "E.164 phone for WhatsApp"
        timestamptz verified_at "nullable"
    }
    workspaces {
        uuid id PK
        text name
        text slug "unique, used in deep links"
        text type "PERSONAL | BUSINESS | custom, metadata only"
        text timezone
        text locale
        text currency "ISO 4217"
        text plan_key "free | ... ; limits in plan_limits"
        text status "ACTIVE | SUSPENDED | ARCHIVED"
        timestamptz created_at
    }
    workspace_members {
        uuid id PK
        uuid workspace_id FK
        uuid user_id FK
        text role "OWNER | ADMIN | ADVISOR | TESTER | VIEWER"
        text status "INVITED | ACTIVE | SUSPENDED | REMOVED"
        uuid invited_by_user_id "nullable"
        timestamptz joined_at
    }
    workspace_microapps {
        uuid workspace_id PK, FK
        text microapp_key PK "appointments | finance | ..."
        boolean enabled
        jsonb settings "validated by the micro-app's settings schema"
        timestamptz enabled_at
    }
    contacts {
        uuid id PK
        uuid workspace_id FK
        text display_name
        text notes "nullable"
        timestamptz created_at
    }
    contact_identities {
        uuid id PK
        uuid workspace_id FK
        uuid contact_id FK
        text channel "WHATSAPP | WEB_WIDGET | API | ..."
        text external_id "phone, visitor id, or tenant user id"
        text identity_level "ANONYMOUS | DECLARED | VERIFIED"
        text verification_method "nullable: CHANNEL | TENANT_TOKEN | OTP"
        timestamptz verified_at "nullable"
    }
```

Key constraints:

- `user_channel_identities`: unique `(channel, external_id)`. A phone number belongs to one user, platform-wide.
- `workspace_members`: unique `(workspace_id, user_id)`.
- `contact_identities`: unique `(workspace_id, channel, external_id)`. The same phone can be a contact in several workspaces (a client of two different barbers), but only once per workspace.

Contacts arrive in more ways than a phone number: an anonymous visitor of a website widget, someone who typed their email, or a user already logged in on the tenant's own site whose identity the tenant signs for. `identity_level` records how much we trust each identity; tools declare the minimum level they need ([ADR-0008](../decisions/0008-chatbot-platform-core.md)).

Why two identity tables: a **user** is someone who uses the product (owns or belongs to workspaces). A **contact** is someone a workspace deals with (the barber's client, an interview candidate). The same person can be both, in different roles, and they are never merged automatically.

Roles are a column, not tables. The role-to-permission map lives in code (`authorization` module) until custom roles are needed.

## 4. Platform: conversations, executions, notifications

```mermaid
erDiagram
    conversations ||--o{ messages : "contains"
    executions ||--o{ execution_events : "records"
    conversations ||..o{ executions : "triggers (by id)"
    messages ||..o| executions : "trigger_message_id"

    conversations {
        uuid id PK
        uuid workspace_id FK
        uuid chatbot_id "by id"
        uuid channel_id "chatbot_channels.id, by id"
        text channel
        text external_id "who is on the other side"
        uuid contact_id "nullable, by id"
        uuid party_id "users.id or contacts.id, by id"
        text status "ACTIVE | WAITING_FOR_AGENT | HUMAN | CLOSED"
        uuid assigned_user_id "nullable, human handling it"
        timestamptz last_message_at
        timestamptz created_at
    }
    messages {
        uuid id PK
        uuid workspace_id FK
        uuid conversation_id FK
        bigint position "identity: insertion order"
        uuid channel_id "copied from the conversation"
        text direction "INBOUND | OUTBOUND"
        text author_type "PARTY | ASSISTANT | MEMBER | SYSTEM"
        jsonb content "text, buttons, list, media reference"
        text provider_message_id "nullable, unique per channel"
        text delivery_status "PENDING | SENT | DELIVERED | READ | FAILED"
        timestamptz created_at
    }
    executions {
        uuid id PK
        uuid workspace_id FK
        uuid conversation_id "nullable, by id"
        uuid trigger_message_id "nullable, by id"
        text route "DETERMINISTIC | GRAPH, nullable until finished"
        text status "RUNNING | SUCCEEDED | FAILED"
        text model "nullable"
        int input_tokens
        int output_tokens
        bigint cost_micro_usd
        int last_sequence_number "event counter, incremented atomically"
        timestamptz started_at
        timestamptz finished_at
    }
    execution_events {
        uuid id PK
        uuid workspace_id FK
        uuid execution_id FK
        int sequence_number
        text event_type "router.classification.completed, tool.execution.failed, ..."
        jsonb payload "sanitized, never secrets"
        timestamptz occurred_at
    }
    notifications {
        uuid id PK
        uuid workspace_id FK
        text recipient_type "USER | CONTACT"
        uuid recipient_id
        text channel
        text template_key
        jsonb payload
        timestamptz scheduled_for
        text status "SCHEDULED | SENT | FAILED | CANCELLED"
        int attempts
        text idempotency_key "unique"
        timestamptz sent_at
    }
```

Key constraints:

- `messages`: unique `(channel_id, provider_message_id)`. WhatsApp retries webhooks; a duplicate delivery hits the constraint and is ignored instead of being answered twice. Messages are ordered by `position`, because timestamps can tie within one transaction.
- `conversations`: at most one non-`CLOSED` conversation per `(workspace_id, channel_id, external_id)` (partial unique index). A closed conversation is never reopened; the next message opens a new one. A `party_type` column (`USER | CONTACT`) is added when workspace users talk to chatbots; until then the party is a contact.
- LangGraph checkpoint tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) are created and migrated by LangGraph at startup, one thread per conversation (`thread_id` = conversation id). Alembic ignores them (`migrations/env.py`).
- `execution_events`: unique `(execution_id, sequence_number)`. The inspector resumes from the last sequence it saw. Numbers come from `executions.last_sequence_number` (`UPDATE ... RETURNING`), so concurrent writers never collide. Payloads pass through `shared/redaction.py` before they are stored.
- `notifications.idempotency_key` (e.g. `appointment:<id>:reminder:24h`): rescheduling or a retry never sends the same reminder twice.
- `executions` token and cost columns are the base for per-workspace usage metering.

## 5. Platform: connectors and secrets

```mermaid
erDiagram
    secrets ||..o{ connector_accounts : "secret_id (by id)"

    connector_accounts {
        uuid id PK
        uuid workspace_id FK
        uuid owner_user_id FK
        text provider "GOOGLE | ..."
        text external_account "e.g. the Google account email"
        text[] scopes
        uuid secret_id "OAuth tokens live in secrets"
        text status "ACTIVE | EXPIRED | REVOKED"
        timestamptz created_at
    }
    secrets {
        uuid id PK
        uuid workspace_id FK
        text purpose "OAUTH_TOKENS | TOOL_CREDENTIAL | IDENTITY_SIGNING_KEY | ..."
        bytea ciphertext
        bytea nonce "unique per encryption"
        bytea wrapped_dek
        text key_version
        text format_version "e.g. v1"
        timestamptz created_at
        timestamptz rotated_at
    }
```

`connector_accounts` never stores tokens. Only the `secrets` module decrypts, through `SecretVault`.

## 6. Micro-app: appointments

Designed to be configured, not hardcoded: the same tables cover a barber where the professional confirms, a clinic where the customer confirms 24 hours before, and an HR interview with a Google Meet link.

```mermaid
erDiagram
    booking_types ||--o{ appointments : "of type"
    booking_resources ||--o{ appointments : "attended by"
    booking_resources ||--o{ availability_rules : "works"
    booking_resources ||--o{ availability_exceptions : "except"
    appointments ||--o{ appointment_status_changes : "history"

    booking_types {
        uuid id PK
        uuid workspace_id FK
        text name "Haircut, Technical interview, ..."
        int duration_minutes
        int buffer_minutes
        bigint price_minor "nullable, minor units"
        text currency "nullable"
        text confirmation_mode "AUTO | PROVIDER | CUSTOMER"
        int customer_confirmation_lead_hours "nullable, e.g. 24"
        int[] reminder_offsets_minutes "e.g. {1440, 60}"
        jsonb intake_form_schema "JSON Schema of questions to ask"
        text location_type "IN_PERSON | VIDEO_MEET | PHONE"
        boolean active
    }
    booking_resources {
        uuid id PK
        uuid workspace_id FK
        text kind "MEMBER | ROOM | OTHER"
        uuid member_user_id "nullable, by id"
        text name
        text timezone
        uuid calendar_connector_account_id "nullable, by id"
        boolean active
    }
    availability_rules {
        uuid id PK
        uuid workspace_id FK
        uuid resource_id FK
        smallint weekday "0 = Monday"
        time start_time "resource local time"
        time end_time
        date valid_from "nullable"
        date valid_until "nullable"
    }
    availability_exceptions {
        uuid id PK
        uuid workspace_id FK
        uuid resource_id FK
        timestamptz starts_at
        timestamptz ends_at
        text kind "BLOCKED | EXTRA"
        text reason "nullable"
    }
    appointments {
        uuid id PK
        uuid workspace_id FK
        uuid booking_type_id FK
        uuid resource_id FK
        uuid contact_id "by id"
        timestamptz starts_at
        timestamptz ends_at
        text status "REQUESTED | CONFIRMED | COMPLETED | CANCELLED | NO_SHOW"
        timestamptz provider_confirmed_at "nullable"
        timestamptz customer_confirmed_at "nullable"
        jsonb intake_answers "validated against the type's schema"
        bigint price_minor "snapshot at booking time"
        text currency
        text external_calendar_event_id "nullable"
        text meeting_url "nullable"
        timestamptz created_at
    }
    appointment_status_changes {
        uuid id PK
        uuid workspace_id FK
        uuid appointment_id FK
        text from_status
        text to_status
        text actor_type "CONTACT | MEMBER | ASSISTANT | SYSTEM"
        uuid actor_id "nullable"
        text reason "nullable"
        timestamptz changed_at
    }
```

How the configuration drives behavior:

| `confirmation_mode` | Flow |
|---|---|
| `AUTO` | Booked as `CONFIRMED`. |
| `PROVIDER` | Booked as `REQUESTED`; becomes `CONFIRMED` when the professional accepts (`provider_confirmed_at`). |
| `CUSTOMER` | Booked as `CONFIRMED`; `customer_confirmation_lead_hours` before the start, a notification asks the contact to confirm (`customer_confirmed_at`). No answer follows a policy defined in the type's settings. |

Key constraints:

- **No double booking**, enforced by the database, not only by code: an exclusion constraint on `(resource_id, tstzrange(starts_at, ends_at))` for active statuses (`btree_gist` extension). Two simultaneous requests for the same slot cannot both succeed.
- `price_minor` and `currency` are copied at booking time: changing a type's price does not rewrite past appointments.
- Completing an appointment publishes `AppointmentCompleted`. Appointments does not know finance exists.

## 7. Micro-app: finance

```mermaid
erDiagram
    finance_accounts ||--o{ finance_transactions : "moves"
    finance_categories ||--o{ finance_transactions : "classifies"
    finance_categories ||--o{ finance_categories : "parent"

    finance_accounts {
        uuid id PK
        uuid workspace_id FK
        text name
        text kind "CASH | BANK | CARD | WALLET"
        text currency
        bigint opening_balance_minor
        boolean archived
    }
    finance_categories {
        uuid id PK
        uuid workspace_id FK
        uuid parent_id FK "nullable"
        text name
        text kind "INCOME | EXPENSE"
    }
    finance_transactions {
        uuid id PK
        uuid workspace_id FK
        uuid account_id FK
        uuid category_id FK "nullable"
        text kind "INCOME | EXPENSE | TRANSFER"
        bigint amount_minor "always positive; kind gives the sign"
        text currency
        date occurred_on
        text description
        uuid contact_id "nullable, by id"
        text source_type "MANUAL | CHAT | EVENT"
        text source_ref "nullable, e.g. appointments.appointment:<id>"
        uuid created_by_user_id "nullable"
        timestamptz created_at
    }
```

Key constraints:

- Unique `(workspace_id, source_type, source_ref)` when `source_ref` is set. If `AppointmentCompleted` is delivered twice, the second insert hits the constraint and no duplicate income is created. This is what makes event handling safe to retry.
- Money is stored as integer minor units (`bigint`) plus currency, never as floating point.

## 8. Platform: integrations (tenant APIs as tools)

A tenant registers its own API once (connection) and exposes operations from it (tool definitions). The barber with his own system loads the base URL and credentials, then defines "check stock" or "create order" with typed input and output.

```mermaid
erDiagram
    connection_groups ||--o{ tool_definitions : "exposes"
    tool_definitions ||--o{ tool_executions : "runs"

    connection_groups {
        uuid id PK
        uuid workspace_id FK
        text name
        text base_url "HTTPS only"
        text auth_type "NONE | API_KEY | BEARER_STATIC | BEARER_ROTATING | OAUTH2_CLIENT_CREDENTIALS"
        jsonb auth_config "non-secret: header name, token endpoint, refresh rules"
        uuid secret_id "nullable, by id"
        text[] allowed_hosts
        int timeout_ms
        text status "ACTIVE | DISABLED | FAILING"
    }
    tool_definitions {
        uuid id PK
        uuid workspace_id FK
        uuid connection_group_id FK
        text name "unique per workspace"
        text description "what the model reads to decide"
        text http_method
        text path_template "e.g. /orders/{order_id}"
        jsonb input_schema "JSON Schema"
        jsonb output_schema "JSON Schema"
        jsonb request_mapping "input to path, query, headers, body"
        text min_identity_level "ANONYMOUS | DECLARED | VERIFIED"
        boolean requires_confirmation
        int version
        text status "DRAFT | PUBLISHED | DISABLED"
    }
    tool_executions {
        uuid id PK
        uuid workspace_id FK
        uuid execution_id "by id"
        text tool_kind "MICROAPP | CUSTOM"
        text tool_ref "appointments.book or tool_definitions.id"
        uuid tool_definition_id FK "nullable"
        text status "SUCCEEDED | FAILED | TIMED_OUT | REJECTED"
        int http_status "nullable"
        int duration_ms
        jsonb request_summary "sanitized"
        jsonb response_summary "sanitized"
        timestamptz started_at
    }
```

Key constraints:

- Credentials live only in `secrets` (encrypted); `auth_config` never contains a secret value.
- `allowed_hosts` and the SSRF rules in [04-integrations-and-secrets.md](04-integrations-and-secrets.md) apply to every call.
- Rotating bearer tokens are refreshed by the runtime and written back to `secrets`, never cached in plain text in the database.
- `tool_executions` records both micro-app tools and custom tools, so the inspector shows them together.

## 9. Infrastructure: outbox

```mermaid
erDiagram
    outbox {
        uuid id PK
        uuid workspace_id
        text event_type "appointments.appointment_completed"
        int event_version
        jsonb payload "the serialized DomainEvent"
        timestamptz created_at
        timestamptz dispatched_at "nullable"
        int attempts
    }
```

Written in the same transaction as the state change that produced the event. A worker dispatches pending rows to subscribers and marks them dispatched.

## 10. Rules for every table

1. **Tenant column.** Every tenant-owned table has `workspace_id` (models extend `WorkspaceOwnedModel`), including child tables, so every query and future RLS policy filters on one column. Platform-wide tables (`users`, `user_channel_identities`, `plan_limits`) are the only exceptions.
2. **IDs.** UUID primary keys generated by the application. Composite indexes start with `workspace_id`.
3. **Time.** `timestamptz` (UTC) for instants. Local wall-clock values (`availability_rules.start_time`) are stored with the timezone they belong to.
4. **Money.** `bigint` minor units + ISO 4217 currency.
5. **Status columns.** Text with a `CHECK` constraint listing the allowed values, mirrored by a Python `StrEnum`.
6. **JSON columns.** Only for data whose shape is defined by configuration (`intake_form_schema`, `settings`, `content`). Always validated by a Pydantic model or JSON Schema before writing.
7. **No cross-module foreign keys** except to `workspaces.id` and `users.id`. Cross-module references are plain UUID columns named after the target (`contact_id`).
8. **Deletion.** Business records are archived or cancelled, not deleted. Hard deletion follows the retention policy (open decision).

## 11. Open questions for this model

| Question | Proposal |
|---|---|
| How long are anonymous widget contacts kept? | Expire after a configurable period without activity unless they become `DECLARED` or `VERIFIED`. |
| How does a tenant configure identity verification for the widget? | Per-channel signing secret (HMAC/JWT shared secret in `secrets`) or a JWKS URL in channel settings. |
| Does the MVP need human handoff tables? | No. The `conversations.status` column is enough until advisors exist. |
| What happens to a `CUSTOMER`-mode appointment that is never confirmed? | A per-type policy in `booking_types` settings: keep, cancel, or alert the professional. |
| Recurring appointments? | Out of the MVP. |
