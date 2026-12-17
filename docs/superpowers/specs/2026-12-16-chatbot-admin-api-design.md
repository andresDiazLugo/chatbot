# Chatbot admin API and prompt sections: design

Status: proposed. Date: 2026-12-16.

## Why

The dashboard cannot manage a chatbot yet: creating, editing, versioning and publishing exist only as CLI commands. A business owner also has to write the whole behavior of the bot as one free text block (`instructions`). This design lets the dashboard do all of it over HTTP, and gives the prompt a fixed structure the platform controls.

## Goals

- Create, list and read chatbots of a workspace; edit the draft; list versions; restore a version; publish. All over HTTP, all reusing the existing `service.py` functions.
- A prompt made of fixed sections defined by the platform: `role`, `tone`, `business`, `rules`.
- The API is published in `contracts/` from the first release, so its shape must not need a breaking change later.

## Non-goals

- Archiving, pausing or deleting chatbots (separate decision: what happens to its channels and conversations).
- A test chat inside the dashboard, WhatsApp channel management over HTTP, custom sections per tenant.
- Changing the first message of the widget: `welcome_message` belongs to the channel and stays there.
- Retiring `instructions`: kept as a field of its own, possibly removed in a later, separate step.

## Approaches considered

For the sections: **A** replace `instructions` with the sections (clean model, but a breaking change plus a migration of stored versions and a different CLI); **B** add the sections and keep `instructions` as an optional "additional instructions" field (chosen: additive, no migration, existing data and CLI keep working). The cost of B is one field that overlaps a little with `rules`.

## Prompt sections

`ChatbotConfig` gains `prompt: PromptSections`, all fields optional text with a maximum length, none personalized by the tenant beyond their content:

| Section | Meaning | Max length |
|---|---|---|
| `role` | who the bot is and what it is for | 1000 |
| `tone` | how it speaks (register, language) | 500 |
| `business` | what the business does, hours, facts it must know | 3000 |
| `rules` | what it must and must not do | 2000 |

- `instructions` becomes optional (default empty, same 8000 limit). A config must have at least one non-empty section or instructions, so a chatbot is never published blank.
- Old stored versions have no `prompt` key; the defaults make them valid, so there is no migration.
- A single function `render_system_prompt(config) -> str` in `chatbot/prompt.py` builds the system message: fixed order (role, tone, business, rules, additional instructions), a fixed title for each non-empty section, empty ones skipped. The supervisor uses it instead of `config.instructions`. The platform's own layers (page context, knowledge) stay after it as today.
- The text is the tenant's own content and is not trusted as a security boundary (AGENTS.md rule 4): tools, identity levels and channels are still enforced in code.

## HTTP API

Router `chatbot/admin_router.py`, prefix `/workspaces/{workspace_id}/chatbots`, tag `chatbots`. Authorization as in the widget and knowledge routers: active members read, OWNER and ADMIN write, other people get 404 `workspace_not_found`; every service call is scoped by `workspace_id`, so a guessed chatbot id from another workspace is a 404. Bodies are read through `read_json` with a 64 KiB cap.

| Route | Does |
|---|---|
| `GET ""` | chatbots of the workspace that are not archived (new `service.list_chatbots`) |
| `POST ""` | create with a first draft (`CreateChatbot`), 201 |
| `GET /{chatbot_id}` | `ChatbotInfo` |
| `GET /{chatbot_id}/versions` | versions, newest first, with their config |
| `PUT /{chatbot_id}/draft` | replace the draft with a `ChatbotConfig` |
| `POST /{chatbot_id}/versions/{version_number}/restore` | copy a version into a new draft |
| `POST /{chatbot_id}/publish` | publish the draft |

Operation ids follow `chatbots-<function>`. The existing errors (`ChatbotNotFoundError`, `NoDraftToPublishError`, `UnknownToolsError`, `ChatbotVersionNotFoundError`, plan limits) already carry their codes. Writes commit in the same transaction as the service call.

## Delivery

Two pull requests, in this order:

1. **Prompt sections:** `PromptSections`, `render_system_prompt`, supervisor change, tests (render order and skipping, old configs still valid, at-least-one-text rule, limits, supervisor sends the rendered prompt), docs. Additive contract change.
2. **Admin API:** `list_chatbots`, the router, tests (roles, cross-workspace guessed ids, body cap, publish without a draft, unknown tools, versions and restore), `contracts/` regenerated, README and architecture docs.

## Risks

- Prompt change touches what every conversation sends to the model: covered by the render and supervisor tests, and by running a live chat against the local fake model endpoint, never the real key.
- The API is authorization-sensitive (item 2): the cross-workspace and role tests are mandatory, and the second pull request gets an independent review.
