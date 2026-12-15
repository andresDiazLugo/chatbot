# ADR-0004: WhatsApp as the pilot channel

- Status: Accepted for the pilot; commercial use needs review
- Date: 2026-12-14

## Context

The pilot must be reachable from a chat users already have. Scope: one WhatsApp Business number owned by the team, used only by the two developers.

## Decision

Integrate the WhatsApp Business Platform (Cloud API) as the first channel, behind a channel adapter so the conversation engine never depends on WhatsApp specifics.

## Risks and constraints

- **Meta policy on AI providers.** Since 2025-10-15 for new API users and 2026-01-15 for existing ones, the WhatsApp Business Solution terms bar general-purpose AI assistants from using the API. Business bots (support, sales, notifications) remain allowed. A multi-micro-app personal assistant offered to the public over WhatsApp may fall under this restriction. This must be reviewed against the current terms before any public launch.
- 24-hour customer service window; outside it, only approved templates can be sent (affects reminders).
- Webhooks must be verified (signature) and processed idempotently (Meta retries deliveries).

## Mitigation

- Keep channels pluggable. Telegram (no comparable restriction, free bot API) is the fallback messaging channel.
- Position each micro-app as a concrete service, not open-ended chat.
- Update (2026-12-15, [ADR-0008](0008-chatbot-platform-core.md)): the product is a platform where each tenant's chatbot serves that tenant's customers (support, bookings, sales). That is the business-bot use case the terms keep allowing, which lowers this risk. Review the current terms again before public launch.

## Consequences

- Channel adapter boundary from the first commit.
- Reminders must use templates or another channel when the window is closed.
