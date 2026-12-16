# Embeddable web chat (widget): design

Status: draft for approval. Project 1 of 2 (see "Order of work").
Builds on [ADR-0008](../../decisions/0008-chatbot-platform-core.md) (the `WEB_WIDGET` channel), [roadmap step 3](../../roadmap.md) and the own authentication ([ADR-0010](../../decisions/0010-own-authentication.md)).

## Intent

A tenant pastes one `<script>` tag into any website and their chatbot appears there, looking the way they chose and behaving the way they chose: always visible, or hidden until something happens (a click on an image, time on the page, a scroll), and aware of which page the visitor is on.

**Why:** several prospective tenants care about the website chat much more than WhatsApp. It is also the fastest way to see the product working on a real page. WhatsApp becomes the last channel. The roadmap changes accordingly (this work moves ahead of step 2).

**What makes it special:** it is highly customizable (icon, shape, colors, texts, position), and it is contextual (what the chatbot says depends on the page).

## Order of work

This is two projects. Each gets its own design, plan and pull requests.

1. **This design: the widget channel.** Public API, visitor identity, abuse protection, the stored customization, activation modes and triggers, per-page rules with a **manually written** page context, the admin API the dashboard will call, and the script itself.
2. **Next design: page knowledge.** The tenant lists pages (or a site); the backend fetches them safely, an LLM extracts what matters, and the result fills the per-page context that project 1 already reads. It needs an SSRF-safe fetcher, storage and refresh rules, so it is designed after project 1 ships.

Project 1 is complete without project 2: a tenant can write each page's context by hand. Project 2 only automates filling it.

## Goals

- One script tag installs the chat. Nothing else is needed on the host page.
- The tenant customizes the look and the behavior; the backend stores and serves it. The dashboard (built by the frontend developer) edits it through an authenticated API; until it exists, a command-line tool does the same.
- Activation modes: always visible, or hidden until an event.
- Page rules: for a URL pattern, choose whether the chat shows, which triggers apply, the greeting, suggested questions and the context the chatbot receives.
- The public key can be in the browser, so abuse protection (origins, rate limits, cost caps, size limits) is built in from day one ([ADR-0008](../../decisions/0008-chatbot-platform-core.md)).
- The same conversation continues across page loads for the same visitor.

## Non-goals (this design)

- The AI page analyzer (project 2).
- Streaming replies (SSE). Version 1 answers with the full message and a typing indicator. The message endpoint is shaped so streaming can be added later.
- Visitor identity above `ANONYMOUS` (declared or tenant-signed identity), the `API` channel, human handoff, analytics, uploading icon files, draft and publish of widget settings, the dashboard UI itself, WhatsApp.

## Anti-goals (a failure even if it works)

- The script slows down or breaks the host page: heavy download, global CSS or JS leaking in or out, errors thrown into the host page.
- Anyone with the public key can drain the tenant's model budget.
- A visitor can read another visitor's conversation, or one tenant's data reaches another tenant.
- Internal notes written as page context reach the browser.
- The chat collects personal data from the host page without the tenant intending it.

## Constraints

- [AGENTS.md](../../../AGENTS.md) rules apply. In particular: workspace isolation (public endpoints find the workspace through the channel, admin endpoints through membership), authorization in the backend, prompts are not a security boundary, untrusted input (visitor messages and page context are data, never instructions), and open-source-only infrastructure.
- The widget channel already exists as a type (`ChannelType.WEB_WIDGET`). `public_key` and `allowed_origins` do not exist yet in `chatbot_channels` (they were planned for this step).
- The supervisor answers with a whole reply, not a stream.
- There is no object storage. Icons are chosen from a built-in set or given as an HTTPS URL.
- Browsers give no reliable cookies to a widget on another site, so the visitor is identified by a token the script keeps in `localStorage`, not by a cookie. The login cookie of [ADR-0010](../../decisions/0010-own-authentication.md) is not used here.

## Approaches

**Where the chat lives in the host page**

| Approach | Trade-off |
|---|---|
| **A. Shadow DOM, in the host page (chosen)** | CSS isolated both ways, one origin, triggers can read the host DOM (a click on a given image). The script is trusted by the tenant, who embedded it. |
| B. iframe for the chat window | Strongest isolation, but triggers still need host-page access, so it needs a launcher outside plus `postMessage` plumbing, and a second document to serve and secure. |
| C. Plain DOM, no isolation | Simplest, but the host's CSS will break it. Rejected. |

**How customization reaches the script**

| Approach | Trade-off |
|---|---|
| **A. The script fetches the settings by public key at load (chosen)** | Changes apply without touching the tenant's page. One extra small request, cacheable. |
| B. Settings in `data-` attributes of the tag | No request, but every change needs the tenant to edit their site. Rejected. |

**Where the settings are stored**

| Approach | Trade-off |
|---|---|
| **A. Look and behavior in the channel's `settings` (JSON, validated by a typed schema); page rules in their own table (chosen)** | Appearance is small and changes shape over time; page rules are many, ordered and carry larger text, and project 2 will attach analyzed content to them. |
| B. Everything in one JSON column | Simple, but a rule list with long texts makes one large row that every widget load reads. |
| C. A column per appearance option | Every new option is a migration. Rejected. |

**Reply delivery in version 1**

Full reply over plain HTTP, with a typing indicator (chosen). SSE needs a streaming path through the supervisor and the model adapter, which is a separate change; the API is kept compatible with it.

## Design

### Pieces

1. **`widget.js`** (new `widget/` directory, TypeScript, built with esbuild, no runtime dependencies, tests with vitest + jsdom). Served by the backend at `/widget/v1/widget.js` with long cache headers and a versioned URL.
2. **Public API** (`/widget/v1/...`, no login, key + origin check).
3. **Admin API** (authenticated with `CurrentUser`, scoped to the workspace) to read and write the settings and page rules. This is what the dashboard calls.
4. **Management commands** for the same operations (`add-web-channel`, `set-widget-settings`, page rule commands), because the dashboard does not exist yet.

### The channel and the key

- A `WEB_WIDGET` channel has a **public key** (`pk_` plus random characters, unique) and a list of **allowed origins** (exact `scheme://host[:port]`). Both are columns of `chatbot_channels`. The public key is also the channel's `external_account_id`, so the existing channel resolution keeps working.
- A disabled channel does not resolve.

### Public API

All requests carry the public key. The `Origin` header must be one of the channel's allowed origins, otherwise `403`. CORS is answered **per channel** (the response allows only that origin), not from the global `WEB_ORIGINS`.

| Endpoint | Behavior |
|---|---|
| `GET /widget/v1/config?key=` | The public part of the settings: appearance, activation mode, and the page rules' visibility, triggers, greeting and suggested questions. **Never** the page context text. Short cache with an ETag. |
| `POST /widget/v1/visitors` `{key}` | Creates an anonymous visitor and returns a **visitor token** once (`mhv_`, random). The script keeps it in `localStorage`. Only a SHA-256 of the token is stored: it is the `external_id` of a contact with channel `WEB_WIDGET` and identity level `ANONYMOUS`. |
| `POST /widget/v1/messages` `{text, client_message_id, page: {url, title}}` with `Authorization: Bearer mhv_...` | Stores the visitor's message, answers it and returns the reply. `client_message_id` makes retries idempotent. The reply goes through the same traced path as every other channel. |
| `GET /widget/v1/messages` | The visitor's own conversation, so the chat survives a page load. A visitor can only ever read their own. |

Everything the visitor sends (text, page URL and title) is untrusted data. The page URL is used only if its origin is one of the allowed origins; otherwise the message is answered with no page context.

### Abuse protection

The `Origin` check stops other websites from embedding a tenant's chat with their key from a browser. It does **not** stop a script that fakes the header, so the real defenses are limits:

- Per visitor token, per IP and per channel rate limits.
- A **daily message cap per channel** (a setting with a safe default) as the cost ceiling. When it is hit, the chat answers with a fixed "unavailable" message and calls no model.
- Maximum message length (1,000 characters), maximum page URL and title length, maximum history returned.
- Limits answer `429` with `Retry-After`; the script shows a friendly state.
- Greetings and fixed answers use the deterministic router and never call a model ([AGENTS.md](../../../AGENTS.md), "Deterministic first").

### Customization (stored in the channel `settings`)

Validated by a typed schema with a `schema_version`; unknown fields are rejected; total size is capped. Example of the shape (names are the builder's to finish):

```json
{
  "schema_version": 1,
  "appearance": {
    "launcher": {
      "shape": "CIRCLE",
      "size": "MEDIUM",
      "icon": {"kind": "PRESET", "name": "chat-1"},
      "label": null,
      "position": "BOTTOM_RIGHT",
      "offset": {"x": 20, "y": 20}
    },
    "window": {
      "title": "Barber Shop",
      "subtitle": "We usually reply in a minute",
      "avatar": {"kind": "URL", "url": "https://example.com/logo.png"},
      "welcome_message": "Hi! How can I help?",
      "input_placeholder": "Write a message",
      "size": "MEDIUM",
      "corner_radius": 16
    },
    "colors": {"primary": "#1E6FD9", "background": "#FFFFFF", "bot_bubble": "#F1F3F5", "user_bubble": "#1E6FD9"},
    "theme": "AUTO",
    "font": "SYSTEM",
    "show_powered_by": true
  },
  "behavior": {
    "activation": "ALWAYS",
    "triggers": [],
    "daily_message_cap": 500
  }
}
```

- **Shapes:** a fixed set (circle, rounded square, speech bubble, pill with a text label). New shapes are added in code, not by tenants.
- **Icon:** a built-in preset name, or an HTTPS URL (checked for scheme and length). File upload is a later decision (it needs storage).
- **Colors:** `#RRGGBB` only. The palette shown to the tenant (the predefined colors) is a dashboard concern; the backend validates and stores. The script picks readable text colors by contrast, so a tenant cannot make the chat unreadable by choosing one color.
- **Font:** a preset of system font stacks. No external fonts (no third-party requests, no tracking).
- **Texts** are plain text; the script never renders them as HTML.

### Activation and triggers

- `activation: ALWAYS`: the launcher is visible on every page (unless a page rule hides it).
- `activation: ON_EVENT`: the launcher is hidden until a trigger fires.
- A **trigger** is an event plus an action. Events: a click on elements matching a CSS selector (for example an image), seconds on the page, scroll percentage, and exit intent. Actions: show the launcher, open the chat, or show a short proactive message.
- The page can also drive the chat with a small JavaScript API (`MicroHub.open()`, `close()`, `show()`, `hide()`), for tenants who want their own buttons.
- Selectors are the tenant's own configuration, run inside a try/catch; a bad selector disables that trigger and never throws into the host page.

### Page rules and context

An ordered list per channel; the **first rule whose URL pattern matches** the visitor's page wins. A rule has: a name, a URL pattern (path prefix or glob, matched against the page path), whether the chat is shown on that page, its triggers (overriding the default), a greeting, suggested questions, and a **context** text (up to a few thousand characters).

- The context is **server-side only**. When a message arrives with a page, the backend finds the matching rule and gives its context to the chatbot as a clearly delimited block of untrusted reference data ("what the visitor is looking at"), never as instructions. The chatbot's allowed tools and permissions do not depend on it.
- With no matching rule the chatbot works from its normal instructions.
- The rule table also carries a field for where the context came from (written by hand now; analyzed later), so project 2 attaches to it without reshaping it.

### Admin API and commands

- Read and replace the channel's appearance and behavior; create, edit, reorder and delete page rules; create the channel and manage its allowed origins and key.
- Every route requires a logged-in member of the workspace with a role allowed to manage chatbots, checked in the use case through the central policy ([AGENTS.md](../../../AGENTS.md), rule 2). Other workspaces' channels answer `404`.
- Settings changes take effect immediately (no draft in version 1).
- The commands do the same without a login, like the existing `add-whatsapp-channel`.

### The script

- **Loading:** a small loader only (target budget: a few KB gzipped) that fetches the settings and renders the launcher; the chat window code loads when first needed. It is `defer`/async friendly and adds one global, `window.MicroHub`.
- **Isolation:** everything inside a Shadow DOM. No styles, fonts or requests to third parties. No cookies.
- **Behavior:** keeps the visitor token and the last-seen state in `localStorage`; any failure (network, server down) degrades to a hidden or "unavailable" launcher and never throws into the host page.
- **Accessibility:** keyboard operable, focus management on open and close, labels, and screen-reader announcements for new messages. Respects reduced motion.
- **Language:** default texts in Spanish and English; the tenant's own texts override them.
- **Events:** SPA-aware: it re-evaluates page rules when the URL changes without a reload.

### Documentation and decisions to record

- An ADR for the widget (visitor token, settings model, per-channel CORS), and the roadmap reordered (web chat before step 2).
- The data model document gets the new columns and tables.
- README: how to try it on a local test page.

## Testing (what must be proven)

- **Public API:** origin allowed and refused; CORS answers only the channel's origin; unknown or disabled key; a visitor cannot read another visitor's conversation, including with guessed ids; idempotent `client_message_id`; rate limits and the daily cap stop the model call; size limits; the visitor token is stored only hashed; no page context in the public config.
- **Cross-workspace isolation** for the admin API, including guessed channel and rule ids.
- **Settings validation:** colors, URLs, shapes, sizes, unknown fields, the size cap.
- **Page rules:** first-match order, no match, a page URL from a foreign origin is ignored; context reaches the chatbot as delimited data and cannot change tools.
- **Script (vitest + jsdom):** activation modes; each trigger; bad selector; Shadow DOM isolation; no global leakage beyond `window.MicroHub`; failure degrades silently; keyboard and focus behavior.
- **End to end:** a static test page with the script tag, against a local backend.
- **Secrets and logs:** no visitor token and no page context in logs.

## Calls made after the design review

A fresh reader of this document asked nine questions. These are the answers; each is a call of the design's author and can be changed.

1. **Reply path.** `POST /widget/v1/messages` waits for the reply and returns it, using the shared reply helpers that the terminal chat already uses (`ask_responder`, `finish_reply`), not the webhook acknowledgement path. The model call has a timeout; on failure or timeout the visitor gets a fixed "try again" message and the execution is recorded as failed. A retry with the same `client_message_id` returns the stored reply if there is one and never re-runs the model; a duplicate of a message still being answered gets `409` and the script then reads the history.
2. **Page context in the supervisor.** `ReplyContext` gets one optional field for the page context. The supervisor wraps it in a delimited block of reference data. This touches the shared chatbot contract, so it is its own small, separately reviewed slice.
3. **Model.** A real model is used when `OPENAI_API_KEY` is set; without it the placeholder answers. Tests use a fake responder, including the end-to-end test.
4. **Rate limits.** A small generic fixed-window counter is added to `shared/` (atomic Postgres upsert, same idea as the authentication throttles). The authentication code is not refactored in this work. The client-IP rule (trusted proxies only) is moved to `shared/` and the identity module imports it from there, with its existing tests unchanged.
5. **Origins.** Entries are exact, several are allowed (for example `www`, the apex domain and staging), no wildcards. A request without `Origin` is refused on every public endpoint; to test locally, add the local page's origin and let the script run from it.
6. **Page patterns.** Matched against the path only (no query string or fragment), case-sensitive, trailing slash ignored. `*` matches inside one path segment and `**` across segments; a pattern without a wildcard is an exact path. At most 50 rules per channel.
7. **Roles.** `OWNER` and `ADMIN` can change widget settings, page rules, origins and keys; every other active member can read them. Membership comes from the workspaces contract.
8. **Serving the script.** The bundle is built by CI and by the deploy, and it is not committed. The backend serves it from the build output and answers a clear `404` if it was not built.
9. **Visitor lifetime.** In version 1 the visitor token and the conversation do not expire (retention stays an open decision). Creating visitors has a stricter limit than messages (per IP and per channel per day), because each one creates a contact.

## Left to the builder

- Module layout under `app/chatbot/` and the exact table and column definitions (including how the per-channel and per-visitor rate limits are stored; the authentication throttles already use an atomic Postgres counter that can serve as the pattern).
- The exact numeric limits and defaults (they live in settings).
- The built-in icon set and shapes, the CSS, and the default texts.
- The build and test tooling of `widget/` (esbuild and vitest are the proposal) and how CI runs it.
- The minimal central policy for the admin routes if none exists yet.
- How a proactive message looks and how long it stays.
- Delivery slices (the work is large; one pull request per slice).

## Open decisions this design leaves for later

- Retention of anonymous visitors ([data model](../../architecture/06-data-model.md), open question).
- Icon upload and its storage.
- Draft and publish of widget settings, for dashboard previews.
- Tenant-signed visitor identity and the `API` channel.
