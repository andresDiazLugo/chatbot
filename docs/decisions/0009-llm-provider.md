# ADR-0009: OpenAI as the LLM provider

- Status: Accepted
- Date: 2026-12-15

## Context

The supervisor agent (issue #15) needs a model. The "open source only" rule in `AGENTS.md` was meant for infrastructure: the database, queues, hosting, and libraries must be free to self-host. It was never meant for the model itself. A paid model gives better answers, tool calling, and instruction following than a model we could run ourselves. A self-hosted Ollama setup was tried before, and the results were poor.

## Decision

- **Provider:** OpenAI, through its API.
- **Default model:** `gpt-6-luna`. It costs $0.10 per million input tokens and $0.50 per million output tokens, against $0.25 and $2.00 for `gpt-5-mini`, according to third-party price lists read in December 2026. Check OpenAI's pricing page before quoting these numbers.
- **The model is configuration, not code.** Each chatbot version may set `model.name`; the platform default comes from `LLM_MODEL`.
- **One adapter boundary.** The engine talks to a `ChatModel` adapter, never to the OpenAI SDK directly. Tests use a fake model.
- **Secrets:** `OPENAI_API_KEY` is a platform setting (`SecretStr`). It is never logged, traced, or sent anywhere but OpenAI.
- **Usage:** every model call records its input and output tokens, and its cost in micro-USD, on the execution ([data model](../architecture/06-data-model.md), section 4). Per-workspace budgets come later.
- **Scope of rule 10:** rule 10 in `AGENTS.md` now applies to infrastructure and libraries. Paid model APIs are allowed.

## Alternatives

- **Self-hosted Ollama:** free and private, but tried before with poor answers, and it needs hardware.
- **Free tiers of hosted APIs (Gemini, Groq):** rate limits and terms that can change without notice.
- **`gpt-5-mini`:** more expensive than `gpt-6-luna` for this workload.

## Consequences

- The platform pays per token. Usage is recorded from the first call, so costs are visible before budgets exist.
- Contact messages are sent to OpenAI. This must be stated in the privacy terms; the "Privacy and retention" open decision stays open.
- Changing provider later means writing a new adapter. Nothing outside the adapter changes.
