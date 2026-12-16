# Embeddable Web Chat (Widget Channel) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tenant pastes one `<script>` tag into any site and their chatbot appears, customized and page-aware, with the settings stored and served by the backend.

**Architecture:** A new `WEB_WIDGET` channel (public key + allowed origins) under `app/chatbot/widget/`, a public API under `/widget/v1` (visitor token, per-channel CORS and limits, replies returned in the HTTP response through the shared reply helpers), an authenticated admin API for the dashboard, and a separate `widget/` TypeScript project that builds one `widget.js` (Shadow DOM) served by the backend.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2, PostgreSQL; TypeScript, esbuild, vitest + jsdom (widget).

**Spec:** `docs/superpowers/specs/2026-12-16-web-chat-widget-design.md` (read it, including "Calls made after the design review").

## Global Constraints

- [AGENTS.md](../../../AGENTS.md) applies: workspace isolation, authorization in use cases, untrusted input is data, no speculative infrastructure, free-to-self-host dependencies only.
- Workflow: tests first; `uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest && uv run pytest -m integration` from `backend/` before every commit; Conventional Commits ending with `Refs #N`; one issue, branch and PR per slice (see Delivery); never push to `main`.
- Public endpoints live under `/widget/v1`; key prefix `pk_`; visitor token prefix `mhv_`; settings `schema_version` is `1`.
- Allowed origins: exact `scheme://host[:port]`, several allowed, **no wildcards**. A public request without `Origin` is refused. CORS for `/widget/v1` is answered per channel, never from `WEB_ORIGINS`.
- Limits (settings, with these defaults): message text 1,000 characters; at most 50 page rules per channel; at most 5 triggers per rule; widget settings JSON at most 16 KB; page context at most 4,000 characters; daily message cap per channel default 500 (UTC day).
- Colors are `#RRGGBB`; icons are a built-in preset name or an `https` URL (at most 500 characters); fonts are system presets only; no third-party requests or cookies from the script.
- Page patterns: matched against the path only, case-sensitive, trailing slash ignored; `*` inside one segment, `**` across segments; no wildcard means exact path.
- Roles: `OWNER` and `ADMIN` write widget configuration; every other active member reads it; a non-member gets `404`.
- The visitor token is stored only as a SHA-256 hash, **bound to the channel**. Page context never leaves the server.
- Text fields reject NUL and lone surrogates (`identity.contract.is_storable_text`).
- Errors use `{"error": {"code", "message"}}`; limits answer `429` with `Retry-After`.

## Review Focus

Failure modes the spec implies that are most likely to bite, each pinned by a test in the owning task:

1. A page URL on a lookalike host (`https://shop.example.com.evil.test/x`), with a query string, a fragment or upper case: it must not match rules or count as an allowed origin (T3, T6).
2. A visitor token from channel A presented with channel B's key, even in the same workspace: rejected (T6).
3. The same `client_message_id` sent twice at once: one model call, one stored reply (T6).
4. Tenant texts or visitor messages containing `<script>` or HTML: shown as text, never parsed (T8).
5. An oversized or malformed settings body, or a NUL/surrogate in any text field: `422`, never `500` (T3, T6, T7).

## File Structure

- `backend/src/app/chatbot/widget/` (new package): `settings.py` (typed settings), `pages.py` (pattern matching), `origin.py` (origin check and per-channel CORS), `visitors.py` (token and contact mapping), `router.py` (public API), `admin_router.py` (admin API), `policy.py` (who may manage), `serve.py` (the script file).
- `backend/src/app/shared/ratelimit.py`, `shared/http.py` (client IP).
- `backend/src/app/chatbot/{models,contract,service,intake,responder,supervisor,cli}.py`: extended.
- `widget/`: TypeScript project; `widget/test-vectors/page-patterns.json` is shared by backend and script tests.

---

### Task 1: Storage, ADR and data-model docs

**Files:**
- Create: `backend/migrations/versions/<rev>_add_web_widget_tables.py` (after head `d83227d38a8f`), `docs/decisions/0011-web-chat-widget.md`
- Modify: `backend/src/app/chatbot/models.py`, `docs/architecture/06-data-model.md`, `docs/decisions/README.md`
- Test: `backend/tests/migrations/test_widget_migration.py`, `backend/tests/test_model_registry.py` (must keep passing)

**Interfaces:**
- Produces: `ChatbotChannel.public_key: Mapped[str | None]` (unique), `ChatbotChannel.allowed_origins: Mapped[list[str]]` (default `[]`); model `WidgetPageRule(WorkspaceOwnedModel)` in `chatbot/models.py` with `channel_id` (FK cascade), `position: int`, `name`, `url_pattern`, `enabled: bool`, `triggers: list[dict]` (JSON), `greeting: str | None`, `suggested_questions: list[str]` (JSON), `context: str` (default empty), `context_source: str` (`"MANUAL"`), `created_at`; table `rate_limits(key text primary key, count int, window_started_at timestamptz, updated_at timestamptz)` with its model in `app/shared/ratelimit.py` (created in T2, migration here).

- [ ] **Step 1: Write failing migration test** `test_widget_migration_up_down_up`: after `upgrade head` the columns and both tables exist, `public_key` is unique, deleting a channel deletes its rules; `downgrade` removes them and `upgrade` works again. Follow `tests/migrations/test_auth_migration.py`.
- [ ] **Step 2: Run it to see it fail.**
- [ ] **Step 3: Write the migration and models.** `downgrade()` drops the new tables and columns.
- [ ] **Step 4: Run migration tests, `alembic check`, and the full checks.** Expected: all pass.
- [ ] **Step 5: ADR-0011** (visitor token bound to the channel, settings model, per-channel CORS, priority change; supersedes nothing), register it in `decisions/README.md`, and add the columns and tables to `06-data-model.md`.
- [ ] **Step 6: Commit** `feat(chatbot): add web widget storage`.

### Task 2: Rate limiter and shared client IP

**Files:**
- Create: `backend/src/app/shared/ratelimit.py`, `backend/src/app/shared/http.py`
- Modify: `backend/src/app/modules/identity/http.py` (delegate `client_ip` to the shared one)
- Test: `backend/tests/shared/test_ratelimit.py`, existing `tests/modules/identity/test_http.py` (unchanged, must pass)

**Interfaces:**
- Produces: `class RateDecision(Contract): allowed: bool; retry_after_seconds: int`; `async def hit(session: AsyncSession, key: str, *, limit: int, window_seconds: int, now: datetime | None = None) -> RateDecision` (atomic upsert, does not commit; counts the attempt, allowed while count <= limit; `retry_after_seconds` = time left in the window); `def client_ip(request: Request, trusted_proxy_ips: Sequence[str]) -> str | None` with the exact semantics of the current identity function.

- [ ] **Step 1: Write failing tests**: `test_hit_allows_exactly_limit_in_parallel` (12 parallel `hit`s on one key, limit 10, separate NullPool connections: exactly 10 allowed), `test_window_resets_after_window_seconds`, `test_keys_are_independent`, `test_denied_retry_after_is_time_left_in_window`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** `hit` as one `INSERT ... ON CONFLICT DO UPDATE ... RETURNING` (same idea as `identity/throttle.py`; do not touch that file). Move the body of `identity.http.client_ip` to `shared/http.py` and make the identity function call it with `settings.trusted_proxy_ips`.
- [ ] **Step 4: Run the new tests, the identity tests and the full checks.**
- [ ] **Step 5: Commit** `feat(shared): add rate limiter and shared client ip`.

### Task 3: Widget settings schema and page matching

**Files:**
- Create: `backend/src/app/chatbot/widget/{__init__,settings,pages}.py`, `widget/test-vectors/page-patterns.json`
- Test: `backend/tests/chatbot/widget/test_settings.py`, `test_pages.py`

**Interfaces:**
- Produces in `settings.py`: Pydantic models (`extra="forbid"`, frozen) `WidgetSettings` (fields `schema_version: Literal[1]`, `appearance`, `behavior`) with nested `Launcher`, `WindowAppearance`, `Colors`, `Behavior(activation: Literal["ALWAYS","ON_EVENT"], triggers: tuple[Trigger, ...] (max 5), daily_message_cap: int)`; `Trigger(event: CLICK(selector)|TIME_ON_PAGE(seconds 1-600)|SCROLL(percent 1-100)|EXIT_INTENT, action: SHOW_LAUNCHER|OPEN_CHAT|SHOW_TEASER(text))`; `Appearance.show_powered_by: bool` (default true), `Appearance.font` and `Appearance.theme`; enums for shape (`CIRCLE`, `ROUNDED_SQUARE`, `BUBBLE`, `PILL`), size, position, theme, font; `ICON_PRESETS: frozenset[str]`; `DEFAULT_SETTINGS: WidgetSettings`; `def parse_settings(raw: dict[str, Any]) -> WidgetSettings` (raises `ValidationError`; rejects JSON over 16 KB).
- Produces in `pages.py`: `class PageRule(Contract)` (public fields + `context`), `def match_page_rule(rules: Sequence[PageRule], url: str, allowed_origins: Sequence[str]) -> PageRule | None` (first match wins; `None` if the URL's origin is not allowed).

- [ ] **Step 1: Write failing tests**: valid default settings parse; `test_rejects_bad_color` (`red`, `#FFF`, `#GGGGGG`), `test_rejects_http_icon_url`, `test_rejects_unknown_preset_and_unknown_field`, `test_rejects_oversized_settings`, `test_rejects_nul_and_surrogate_in_texts`, `test_more_than_5_triggers_rejected`; `test_page_patterns_match_vectors` reads `widget/test-vectors/page-patterns.json` (cases: exact path, trailing slash, `*` in a segment, `**` across segments, case sensitivity, query string and fragment ignored, root `/`, lookalike host `https://shop.example.com.evil.test/x` returns `None`, origin not in allowed list returns `None`, first match wins).
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** the models and `match_page_rule`; translate patterns to an anchored regex (`*` → `[^/]*`, `**` → `.*`).
- [ ] **Step 4: Run tests and the full checks.**
- [ ] **Step 5: Commit** `feat(chatbot): add widget settings schema and page matching`.

### Task 4: Channel management in the chatbot contract and CLI

**Files:**
- Modify: `backend/src/app/chatbot/{contract,service,repository,cli}.py`
- Test: `backend/tests/chatbot/test_web_channels.py`

**Interfaces:**
- Consumes: `WidgetSettings`, `PageRule` (T3), `ChatbotChannel`, `WidgetPageRule` (T1).
- Produces in `contract.py`:
  - `class AddWebChannel(Contract): allowed_origins: list[str]` (each validated as an exact origin), `settings: WidgetSettings = DEFAULT_SETTINGS`;
  - `class WebChannelInfo(ChannelInfo): public_key: str; allowed_origins: list[str]; settings: WidgetSettings`;
  - `class ResolvedWebChannel(ResolvedChannel): public_key: str; allowed_origins: list[str]; settings: WidgetSettings`;
  - `class PageRuleInfo(PageRule): id: UUID; position: int`;
  - `async def add_web_channel(session, workspace_id, chatbot_id, data: AddWebChannel) -> WebChannelInfo`, `get_web_channel(session, workspace_id, channel_id)`, `update_web_channel(session, workspace_id, channel_id, origins: list[str] | None, settings: WidgetSettings | None) -> WebChannelInfo`, `rotate_public_key(session, workspace_id, channel_id) -> WebChannelInfo`, `list_page_rules(session, workspace_id, channel_id) -> list[PageRuleInfo]`, `replace_page_rules(session, workspace_id, channel_id, rules: list[PageRule]) -> list[PageRuleInfo]` (at most 50; order given is the position), `async def resolve_web_channel(session, public_key: str) -> ResolvedWebChannel | None` (`None` if unknown or disabled; not workspace-scoped, like `resolve_channel`);
  - errors `InvalidOriginError(AppError)` code `invalid_origin`, `TooManyPageRulesError` code `too_many_page_rules`.
- `add_web_channel` sets `external_account_id = public_key` (`pk_` + `secrets.token_urlsafe(18)`), checks the channels plan limit like `add_whatsapp_channel`, and validates the chatbot belongs to the workspace.

- [ ] **Step 1: Write failing tests**: `test_add_web_channel_returns_public_key_and_resolves`, `test_disabled_channel_does_not_resolve`, `test_other_workspace_cannot_see_or_edit_channel` (guessed ids give `ChannelNotFoundError`), `test_origin_must_be_exact` (`https://x.com/path`, `*.x.com`, `http://` with trailing slash rejected), `test_rotate_key_invalidates_old_key`, `test_replace_page_rules_orders_and_caps_at_50`, `test_replace_rules_rejects_context_over_4000`, `test_channel_limit_counts_web_channels`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** service functions, repository queries and the contract wrappers (lazy imports like the existing ones).
- [ ] **Step 4: Add commands** `add-web-channel --workspace-id --chatbot-id --origin <origin>` (repeatable; prints the key), `set-widget-settings --workspace-id --channel-id --file <json>`, `set-page-rules --workspace-id --channel-id --file <json>`; test them like `tests/modules/identity/test_cli.py` (handler called directly, session factory redirected).
- [ ] **Step 5: Run the full checks.**
- [ ] **Step 6: Commit** `feat(chatbot): manage web widget channels`.

### Task 5: Page context in the reply path

**Files:**
- Modify: `backend/src/app/chatbot/responder.py`, `supervisor.py`, `intake.py`
- Test: `backend/tests/chatbot/test_supervisor.py` (extend), `test_intake.py` (extend)

**Interfaces:**
- Produces: `ReplyContext.page_context: str | None = None`; `PendingReply.page_context: str | None = None`; `intake.reply_inline(session: AsyncSession, pending: PendingReply, responder: Responder, *, timeout_seconds: float) -> conversations.MessageInfo` (starts the execution, runs the deterministic router first, then `ask_responder` under `asyncio.wait_for`; on failure or timeout records the failure, stores and returns a fixed "try again" assistant message; stores the reply as `SENT` because the HTTP response is the delivery; shares private helpers with `deliver_reply`, whose behavior does not change); `_CONTACT_CHANNELS` gains a `WEB_WIDGET` entry (`ContactChannel.WEB_WIDGET`, `IdentityLevel.ANONYMOUS`, no verification method).

- [ ] **Step 1: Write failing tests**: `test_page_context_is_a_separate_delimited_system_message` (the supervisor sends the model a block marked as reference data about the page, after the instructions; the text says it is not instructions), `test_no_page_context_leaves_messages_unchanged`, `test_page_context_does_not_change_enabled_tools`, `test_reply_inline_greeting_uses_router_without_model`, `test_reply_inline_timeout_returns_fixed_message_and_fails_execution`, `test_reply_inline_stores_reply_as_sent`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement.** Existing WhatsApp and terminal tests must pass unchanged.
- [ ] **Step 4: Run the full checks.**
- [ ] **Step 5: Commit** `feat(chatbot): carry page context and reply inline`.

### Task 6: Public API

**Files:**
- Create: `backend/src/app/chatbot/widget/{origin,visitors,router,serve}.py`
- Modify: `backend/src/app/main.py` (router; the global CORS middleware must not answer `/widget/v1` preflights), `backend/src/app/config.py` (limits, timeout, dist dir), `backend/src/app/modules/contacts/contract.py` and `conversations/contract.py` only to add the two lookups below if missing
- Test: `backend/tests/chatbot/widget/test_public_api.py` (integration, `httpx.ASGITransport`, `get_session` and the responder overridden)

**Interfaces:**
- Consumes: `resolve_web_channel`, `PageRule`/`match_page_rule`, `hit`, `client_ip`, `receive`, `reply_inline`, `list_recent_messages`.
- Needs (add to contracts if absent): `contacts.find_contact(session, workspace_id, channel, external_id) -> ContactInfo | None`; `conversations.find_open_conversation(session, workspace_id, channel_id, party_external_id) -> UUID | None`.
- Produces in `visitors.py`: `def new_visitor_token() -> str` (`mhv_` + 32 random bytes urlsafe), `def visitor_external_id(channel_id: UUID, token: str) -> str` (SHA-256 hex of `"{channel_id}:{token}"`).
- Endpoints (all need the key and an allowed `Origin`; responses carry `Access-Control-Allow-Origin` for that origin only, `Vary: Origin`; each has an `OPTIONS` preflight):
  - `GET /widget/v1/config?key=` → `{appearance, behavior{activation, triggers}, page_rules[{id, url_pattern, enabled, triggers, greeting, suggested_questions}]}`, `ETag`, short `Cache-Control`; **no** `context`, no `daily_message_cap`;
  - `POST /widget/v1/visitors` body `{key}` → `201 {"token": "mhv_..."}`; stricter limit than messages (per IP per hour, per channel per day);
  - `POST /widget/v1/messages` body `{key, text, client_message_id, page: {url, title}}` with `Authorization: Bearer mhv_...` → `200 {"message": {id, text, created_at}}`; `409 in_progress` for a duplicate still being answered; `429` with `Retry-After`; over the daily cap answers a fixed "unavailable" message and calls no model;
  - `GET /widget/v1/messages?key=` → the visitor's own messages, oldest first;
  - `GET /widget/v1/widget.js` → the built file from `settings.widget_dist_dir` (`Cache-Control: public, max-age=3600`), or `404 widget_not_built`.
- Error codes: `origin_not_allowed` 403, `channel_not_found` 404, `invalid_visitor` 401, `rate_limited` 429, `in_progress` 409, `message_too_long` 422.

- [ ] **Step 1: Write failing tests**: `test_origin_allowed_and_refused`, `test_missing_origin_is_refused`, `test_preflight_from_tenant_origin_is_answered_even_if_not_in_web_origins`, `test_unknown_and_disabled_key_are_404`, `test_config_has_no_context_and_no_cap`, `test_visitor_token_is_stored_only_hashed`, `test_token_from_channel_a_is_rejected_on_channel_b_same_workspace`, `test_visitor_cannot_read_another_visitors_messages`, `test_duplicate_client_message_id_returns_stored_reply_without_second_model_call`, `test_concurrent_duplicates_one_model_call`, `test_rate_limits_answer_429_with_retry_after`, `test_daily_cap_stops_the_model_call`, `test_message_over_1000_chars_is_422`, `test_nul_and_surrogate_are_422`, `test_page_on_foreign_origin_gets_no_page_context`, `test_page_rule_context_reaches_the_responder`, `test_visitor_creation_limit_is_stricter`, `test_no_token_or_context_in_logs`, `test_widget_js_served_and_404_when_not_built`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** the endpoints; limits keys: `widget:visitor:{external_id}`, `widget:ip:{ip}`, `widget:channel:{channel_id}:{yyyy-mm-dd}`; one in-flight message per visitor by locking the conversation row, with the duplicate check by `client_message_id` before the model call.
- [ ] **Step 4: Run the full checks and an independent security review** (origin and CORS bypasses, token binding, limits, enumeration, secrets in logs, context leakage).
- [ ] **Step 5: Commit** `feat(chatbot): add the public web widget API`.

### Task 7: Admin API

**Files:**
- Create: `backend/src/app/chatbot/widget/{policy,admin_router}.py`
- Modify: `backend/src/app/main.py`
- Test: `backend/tests/chatbot/widget/test_admin_api.py`

**Interfaces:**
- Consumes: `CurrentUser` (identity contract), `workspaces.contract.get_membership`, `WorkspaceRole`, the T4 contract functions.
- Produces: `async def require_member(session, auth_user: AuthenticatedUser, workspace_id: UUID, *, write: bool) -> None` (raises `ChannelNotFoundError`-style `404` for non-members; a member without write rights gets `403 forbidden`).
- Routes (JSON; errors in the standard body):
  - `POST /workspaces/{workspace_id}/chatbots/{chatbot_id}/web-channels`;
  - `GET` and `PATCH /workspaces/{workspace_id}/web-channels/{channel_id}` (origins and settings);
  - `POST /workspaces/{workspace_id}/web-channels/{channel_id}/rotate-key`;
  - `GET` and `PUT /workspaces/{workspace_id}/web-channels/{channel_id}/page-rules` (`PUT` replaces the whole ordered list).
  Cookie-authenticated writes use the existing origin (CSRF) check through `CurrentUser`.

- [ ] **Step 1: Write failing tests**: `test_owner_and_admin_can_write`, `test_advisor_can_read_but_not_write` (`403`), `test_non_member_gets_404`, `test_other_workspace_channel_guessed_id_is_404`, `test_invalid_settings_are_422_with_details`, `test_put_page_rules_replaces_and_orders`, `test_admin_read_includes_context_public_config_does_not`, `test_rotate_key_old_key_stops_working_in_public_api`, `test_unauthenticated_is_401`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement.** The 422 shape is the shared validation handler (no input echo).
- [ ] **Step 4: Run the full checks and an independent review** (authorization and cross-workspace isolation).
- [ ] **Step 5: Commit** `feat(chatbot): add the web widget admin API`.

### Task 8: The script (`widget/`)

**Files:**
- Create: `widget/package.json`, `tsconfig.json`, `vitest.config.ts`, `build.mjs`, `src/{index,api,config,store,pages,triggers,theme}.ts`, `src/ui/{launcher,window,styles}.ts`, `widget/README.md`, `.github/workflows/widget.yml`
- Test: `widget/test/*.test.ts` (vitest + jsdom)

**Interfaces:**
- Consumes: the public API of T6; `widget/test-vectors/page-patterns.json` (T3).
- Produces: `dist/widget.js` (IIFE, minified); `window.MicroHub` with `open()`, `close()`, `show()`, `hide()`; usage `<script src="https://API/widget/v1/widget.js" data-key="pk_..." defer></script>`; `pages.ts` exports `matchPageRule(rules, pathname)` with the same semantics as the backend; `theme.ts` exports `readableTextColor(bg: string): string` (contrast).

- [ ] **Step 1: Scaffold** (npm, esbuild, TypeScript strict, vitest) and the CI workflow (install, typecheck, test, build, **gzip size budget**: loader at most 12 KB, whole bundle at most 40 KB).
- [ ] **Step 2: Write failing tests**: `page patterns match the shared vectors`; `ALWAYS shows the launcher`; `ON_EVENT hides it until the trigger fires`; one test each for `CLICK selector`, `TIME_ON_PAGE`, `SCROLL`, `EXIT_INTENT`; `a bad selector disables only that trigger and throws nothing`; `everything lives in a shadow root and only window.MicroHub is added to the page`; `tenant texts and visitor messages with <script> are text, not HTML`; `network failure leaves a hidden or unavailable launcher and throws nothing`; `Escape closes the window and focus returns to the launcher`; `new messages are announced in an aria-live region`; `reduced motion disables animations`; `URL change in a single-page app re-evaluates the page rules`; `readableTextColor passes contrast 4.5 for every preset color`; `no request goes to a host other than the script's own API`.
- [ ] **Step 3: Run to see them fail.**
- [ ] **Step 4: Implement** the modules; the chat window code loads on first open; default texts in Spanish and English; stores the visitor token and last page in `localStorage` (key namespaced by the public key).
- [ ] **Step 5: Run `npm test`, `npm run build`, the size budget.**
- [ ] **Step 6: Live check** in the built-in browser: backend running, a channel created with `add-web-channel --origin http://localhost:5500`, `python -m http.server 5500` in `widget/examples/`, a test page with the script tag and an image trigger; verify launcher, customization, trigger, a reply, reload keeps the conversation.
- [ ] **Step 7: Commit** `feat(widget): add the embeddable chat script`.

### Task 9: Docs and end-to-end

**Files:**
- Create: `widget/examples/index.html`
- Modify: `backend/README.md` (try it locally: build the widget, create a channel, open the example page; new settings), `docs/roadmap.md`, `docs/decisions/0011-web-chat-widget.md` (final details), `AGENTS.md` (repository map: `widget/`), `.github/workflows/backend.yml` only if backend tests need the built file (they use a temporary dist directory; prefer no change)
- Test: documented live run; no new automated test beyond T6/T8.

- [ ] **Step 1:** Update the docs listed above, including the new `WIDGET_*` settings in the README table.
- [ ] **Step 2:** Run the whole flow from a clean checkout of the branch following the README only; fix the README where it misleads.
- [ ] **Step 3: Commit** `docs: document the web chat widget`.

---

## Delivery

About 4,000 authored lines, so slices of one pull request each, in this order, each on its own issue and branch:

1. **T1-T3:** storage, ADR, limiter, settings and matching (risk: migration, item 1).
2. **T4-T5:** channel management and page context (risk: shared reply contract, item 3).
3. **T6:** public API (risk: security, item 2; independent review).
4. **T7:** admin API (risk: authorization, item 2; independent review).
5. **T8:** script and its CI (risk: delivery, item 5).
6. **T9:** docs and end-to-end check.
