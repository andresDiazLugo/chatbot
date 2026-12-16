# ADR-0011: The embeddable web chat widget

- Status: Accepted
- Date: 2026-12-16

## Context

The web chat is now the priority channel (WhatsApp moves to last). A tenant embeds one script on any site. The chat key is public by design ([ADR-0008](0008-chatbot-platform-core.md)), the host page is on another origin, and the chat must be customizable and aware of the page. The full design is in [the widget design](../superpowers/specs/2026-12-16-web-chat-widget-design.md).

## Decision

- **Channel:** a `WEB_WIDGET` channel has a public key (`pk_...`, also its `external_account_id`) and a list of exact allowed origins, both columns of `chatbot_channels`. Look and behavior live in the channel `settings` (typed, versioned, size-capped). Page rules live in `widget_page_rules`, with their server-side context.
- **Visitors:** an anonymous visitor gets an opaque token (`mhv_...`) that the script keeps in `localStorage`. The token is stored only as a SHA-256 hash **bound to the channel**, so a token never works on another channel. Visitors are contacts with channel `WEB_WIDGET` and identity `ANONYMOUS`. They are not users and do not use the login cookie of [ADR-0010](0010-own-authentication.md).
- **Origins and CORS:** `/widget/v1` answers CORS per channel, only for that channel's allowed origins, and refuses requests without `Origin`. The global `WEB_ORIGINS` list does not apply. The origin check stops other sites from embedding a tenant's chat but not a script that fakes the header, so the real protection is rate limits and a daily message cap per channel.
- **Limits:** a generic fixed-window counter in PostgreSQL (`rate_limits`), the same idea as the authentication throttles.
- **Page context:** stays on the server and reaches the chatbot as delimited reference data, never as instructions and never with effect on tools.
- **Script:** a separate TypeScript project (`widget/`), built to one file, rendered in a Shadow DOM, with no third-party requests or cookies.

## Alternatives

- **Cookie for the visitor:** third-party cookies are blocked or partitioned by browsers, so it is unreliable for a widget.
- **iframe for the chat window:** stronger isolation, but triggers still need host-page access, and it needs a second document to serve.
- **All settings in one JSON column:** simple, but a long rule list makes every widget load read one large row.
- **Streaming (SSE) from day one:** needs a streaming path through the supervisor and the model adapter. Version 1 returns the full reply; the API stays compatible with streaming later.

## Consequences

- The roadmap order changes: the web chat comes before the WhatsApp live test.
- Anonymous visitors and their conversations do not expire in version 1; retention is still an open decision in [the data model](../architecture/06-data-model.md).
- The AI page analyzer is a separate design that fills the per-page context.
