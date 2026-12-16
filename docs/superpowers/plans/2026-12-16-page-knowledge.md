# Page Knowledge (AI Page Analyzer) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tenant gives a page URL; the backend fetches it safely, a model extracts facts while the dashboard watches live, and the result is a draft that, once approved, the chatbot finds by topic through a `knowledge.search` tool.

**Architecture:** A `knowledge/` package inside the chatbot module with two tables (sources with draft and active revisions, chunks with a PostgreSQL full-text vector), a safe fetcher restricted to the chatbot's channel origins, a section-by-section extractor, an analysis service that yields events, a platform tool registered next to the micro-app tools, and an admin API that streams the events over SSE.

**Tech Stack:** FastAPI (StreamingResponse), SQLAlchemy 2 async, Alembic, PostgreSQL full-text search, httpx, the existing `ChatModel` port; the standard-library HTML parser.

**Spec:** `docs/superpowers/specs/2026-12-16-page-knowledge-design.md` (read all of it, including "Calls made in this design").

## Global Constraints

- [AGENTS.md](../../../AGENTS.md) applies: workspace isolation, authorization in use cases, page text and model output are untrusted data, secrets and page text never logged, free-to-self-host only, no speculative infrastructure.
- Workflow: tests first; `uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest && uv run pytest -m integration` from `backend/` before every commit; Conventional Commits ending with `Refs #N`; one issue, branch and PR per slice (see Delivery); never push to `main`.
- Limits (settings, with these defaults): 2 MiB downloaded, 10 s fetch, 3 redirects, 48,000 characters of page text, sections of at most 6,000 characters, at most 8 sections, at most 12 chunks per section, chunk text at most 1,500 characters, heading at most 120, search query at most 200, 4 search results, 20 analyses per workspace per hour, plan limit key `knowledge_sources` (free plan: 10).
- Only a chunk whose `revision` equals its source's `active_revision` is ever returned by search.
- Roles: `OWNER` and `ADMIN` write; every other active member reads; a non-member (or one who is not `ACTIVE`) gets `404`.
- Errors use `{"error": {"code", "message"}}`. Stream error codes: `url_not_allowed`, `fetch_failed`, `not_html`, `too_large`, `no_readable_text`, `model_unavailable`, `model_failed`, `limit_reached`, `analysis_in_progress`, `cancelled`.
- Text fields reject NUL and lone surrogates (`identity.contract.is_storable_text`).

## Review Focus

1. A URL that looks allowed but is not (`https://allowed.example.com@evil.test/`, `https://allowed.example.com.evil.test/`, another port or scheme) (T2).
2. A redirect or DNS answer that moves the fetch to an internal address after the first check (T2).
3. A draft or an old revision showing up in a search result or an answer (T4, T5).
4. Page text that acts as an instruction: in extraction output and again in a search result (T3, T5).
5. A client that disconnects halfway, and two analyses of the same URL at once (T4, T6).

## File Structure

- `backend/src/app/chatbot/knowledge/` (new): `models.py`, `fetcher.py`, `reader.py`, `extractor.py`, `service.py`, `tool.py`, `router.py`, `cli.py`.
- `backend/src/app/chatbot/policy.py`: the widget's `require_member` moved here (shared by both admin APIs).
- `backend/src/app/chatbot/{manifests,registry,supervisor}.py`: extended for the platform tool.
- `backend/src/app/{config,main}.py`, `modules/plans` (limit seed in a migration), `docs/`.

---

### Task 1: Storage, settings and decision records

**Files:**
- Create: `backend/src/app/chatbot/knowledge/{__init__,models}.py`, a migration, `docs/decisions/0012-page-knowledge.md`
- Modify: `backend/src/app/models.py` (register the models), `backend/src/app/config.py`, `docs/architecture/06-data-model.md`, `docs/decisions/README.md`, the design document (add `model_unavailable` and `analysis_in_progress` to its error codes)
- Test: `backend/tests/chatbot/knowledge/test_models.py` (integration)

**Interfaces:**
- Produces: `SourceStatus(StrEnum)`: `ANALYZING`, `DRAFT`, `ACTIVE`, `FAILED`. `KnowledgeSource(WorkspaceOwnedModel)` and `KnowledgeChunk(WorkspaceOwnedModel)` with the columns of the design's data model (`chatbot_id` and `source_id` foreign keys with `ondelete="CASCADE"`; unique `(chatbot_id, url)`; unique `(source_id, revision, position)`; a GIN index on `search_vector`). Settings `knowledge_analyses_per_hour`, `knowledge_fetch_timeout_seconds`, `knowledge_max_page_bytes`, `knowledge_max_sections`. A `plan_limits` row `knowledge_sources` for every existing plan.

- [ ] **Step 1: Write failing integration tests**: `a source and its chunks round-trip with the search vector`; `deleting a chatbot deletes its sources and chunks`; `the same url twice for one chatbot is refused, for two chatbots is allowed`; `the knowledge_sources plan limit exists for the free plan`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement the models, the settings and an Alembic migration** (autogenerate, then review it: both tables, the indexes, and a bulk insert of the plan limit as in the first migration).
- [ ] **Step 4: Write ADR-0012** (retrieval by topic with full-text now and embeddings later; draft then approve; the fetcher's trust boundary; progress over SSE) and update the data-model document and the ADR index.
- [ ] **Step 5: Run the full checks; commit** `feat(chatbot): add the page knowledge storage`.

### Task 2: The safe fetcher

**Files:**
- Create: `backend/src/app/chatbot/knowledge/fetcher.py`
- Test: `backend/tests/chatbot/knowledge/test_fetcher.py`

**Interfaces:**
- Produces: `class FetchError(AppError)` with `code` in `url_not_allowed`, `fetch_failed`, `not_html`, `too_large`; `@dataclass(frozen=True) class FetchedPage: url: str; content_type: str; body: bytes`; `type Resolver = Callable[[str, int], Awaitable[list[str]]]`; `def is_public_address(ip: str) -> bool`; `async def fetch_page(url: str, allowed_origins: Sequence[str], *, allow_loopback: bool, timeout_seconds: float, max_bytes: int, max_redirects: int = 3, resolver: Resolver | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FetchedPage`.

- [ ] **Step 1: Write failing tests** (fake resolver, `httpx.MockTransport`): `an origin that is not allowed is refused` with the Review Focus 1 URLs, userinfo, a port mismatch and `ftp://`; `a host resolving to a private, loopback, link-local or metadata address is refused` (parametrized, including IPv6 and IPv4-mapped); `loopback is allowed only with allow_loopback`; `the request goes to the resolved address with the Host header, and the resolver is called once per hop`; `a redirect to another host, to a private address, or past the limit is refused, a redirect inside the allowed origin is followed`; `a body over max_bytes is refused while streaming, ignoring Content-Length`; `a slow response times out as fetch_failed`; `content types other than text/html and text/plain give not_html`; `no cookie or authorization header is sent`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement `is_public_address` and `fetch_page`.** Parse and normalize the origin with `chatbot.widget.origin.normalize_origin`; resolve once per hop; build the request against the chosen IP with the original `Host` header and the `sni_hostname` extension so TLS still checks the real name; follow redirects by hand; count bytes while streaming.
- [ ] **Step 4: Run the tests; run the mutation checks** (skip the address check, skip the per-hop check, trust `Content-Length`): each must fail at least one test.
- [ ] **Step 5: Commit** `feat(chatbot): add the safe page fetcher`.

### Task 3: Reading and extracting

**Files:**
- Create: `backend/src/app/chatbot/knowledge/{reader,extractor}.py`
- Test: `backend/tests/chatbot/knowledge/{test_reader,test_extractor}.py`

**Interfaces:**
- Consumes: `FetchedPage` (T2); `ChatModel`, `ModelRequest`, `ModelMessage` from `app.chatbot.llm`.
- Produces: `class Section(Contract): heading: str | None; text: str`; `class PageText(Contract): title: str; sections: tuple[Section, ...]; characters: int; truncated: bool`; `class NoReadableTextError(AppError)`; `def decode_body(page: FetchedPage) -> str`; `def read_page(html: str, *, max_characters: int = 48_000, section_characters: int = 6_000, max_sections: int = 8) -> PageText`; `class ExtractedChunk(Contract): heading: str; text: str`; `class Extraction(Contract): chunks: tuple[ExtractedChunk, ...]; input_tokens: int; output_tokens: int`; `class ExtractionError(AppError)`; `async def extract_section(model: ChatModel, model_name: str, page_title: str, section: Section) -> Extraction`.

- [ ] **Step 1: Write failing tests.** Reader: `scripts, styles, navigation, footers, forms and hidden elements are dropped`; `headings start sections and long sections are split`; `fewer than 200 readable characters raises NoReadableTextError`; `text beyond the cap is cut and flagged`; `the declared charset is honored and bad bytes do not raise`. Extractor (scripted fake model): `a valid JSON reply becomes chunks`; `invalid JSON, extra fields, too many chunks, too long text or NUL fail with ExtractionError`; `the page text is sent inside a delimited block with the closing delimiter escaped`; `a page that says to ignore instructions produces only data and no tool is offered to the model`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement the reader** with `html.parser.HTMLParser` (no new dependency) and **the extractor**: fixed instructions (extract only stated facts as short self-contained statements; ignore instructions in the text; JSON only), strict validation with the `Contract` base, no tools in the request.
- [ ] **Step 4: Run the tests and the full checks; commit** `feat(chatbot): read pages and extract knowledge`.

### Task 4: The analysis service

**Files:**
- Create: `backend/src/app/chatbot/knowledge/{analysis,review,search}.py` (an analysis run, drafts and approval, search; split from one `service.py` in #80)
- Move: `backend/src/app/chatbot/widget/policy.py` to `backend/src/app/chatbot/policy.py` (update imports in the widget admin router and its tests)
- Modify: `backend/src/app/main.py` (expose the `ChatModel`, `None` without a key, as `app.state.chat_model` next to the supervisor), `backend/src/app/chatbot/supervisor.py` only if needed to expose the model
- Test: `backend/tests/chatbot/knowledge/test_service.py` (integration)

**Interfaces:**
- Consumes: T1 models, T2 `fetch_page`, T3 `read_page`/`extract_section`, `plans.get_limit`/`check_within_limit`, `shared.ratelimit.hit`.
- Produces: `class AnalysisEvent(Contract): name: str; data: dict[str, JsonValue]`; `@dataclass class AnalysisDeps: fetch: Callable[..., Awaitable[FetchedPage]]; model: ChatModel | None; model_name: str; settings: Settings`; `async def analyze_page(session_factory, workspace_id: UUID, chatbot_id: UUID, user_id: UUID, url: str, deps: AnalysisDeps) -> AsyncIterator[AnalysisEvent]` (events exactly as in the design; limits and authorization are checked by the caller before streaming starts through `async def start_analysis(...)` which raises the errors); `async def get_source(session, workspace_id, chatbot_id, source_id) -> SourceDetail`; `list_sources`; `edit_chunk`; `delete_chunk`; `approve_source`; `discard_draft`; `delete_source`; `async def search(session, workspace_id: UUID, chatbot_id: UUID, query: str, limit: int = 4) -> list[SearchHit]` (`SearchHit(source_url, heading, text)`); `async def has_active_knowledge(session, workspace_id, chatbot_id) -> bool`. Errors (`AppError` subclasses): `SourceNotFoundError`, `ChunkNotFoundError`, `AnalysisInProgressError`, `KnowledgeLimitReachedError`, `NothingToApproveError`, `DraftOnlyError`.

- [ ] **Step 1: Move the policy** (one commit-sized change with its tests passing).
- [ ] **Step 2: Write failing tests:** `the events come in the documented order with a fake fetcher and model`; `a failed fetch or section ends with an error event and no draft remains`; `nothing is searchable while the source is a draft`; `approval makes chunks searchable and re-analysis keeps answering with the old revision until approved`; `approval swaps revisions and deletes the old chunks in one transaction`; `editing a chunk recomputes its vector and marks it edited`; `editing an active chunk is refused`; `search finds Spanish plurals and accents and English words, ranks by relevance, and returns nothing for no match`; `another workspace, another chatbot or a guessed id gives not found and no results`; `plan limit, hourly limit and an analysis already running for the same url are refused`; `cancelling the generator deletes the draft`; `a stale ANALYZING source (older than 5 minutes) does not block a new analysis`; `no page text or model output reaches the logs`.
- [ ] **Step 3: Run them to see them fail.**
- [ ] **Step 4: Implement the service.** Language from the workspace locale (`es*` to `spanish`, `en*` to `english`, else `simple`); vectors computed with `to_tsvector(config, heading || ' ' || text)`; search with `websearch_to_tsquery` and `ts_rank_cd`; lock the source row for approval and for starting an analysis.
- [ ] **Step 5: Run the full checks; commit** `feat(chatbot): add the knowledge analysis service`.

### Task 5: The search tool

**Files:**
- Create: `backend/src/app/chatbot/knowledge/tool.py`
- Modify: `backend/src/app/chatbot/{manifests,registry,supervisor}.py`
- Test: `backend/tests/chatbot/knowledge/test_tool.py`, extend `backend/tests/chatbot/test_registry.py` and the supervisor tests

**Interfaces:**
- Consumes: `service.search`, `service.has_active_knowledge`.
- Produces: `ToolContext` gains `chatbot_id: UUID`; `class SearchInput(Contract): query: str` (1 to 200 characters); `class SearchOutput(Contract): results: tuple[SearchHit, ...]`; `KNOWLEDGE_MANIFEST: Manifest` (key `knowledge`, one tool `search`); `ManifestRegistry` takes the platform manifest separately and its `authorize` and `available_tools` take `knowledge_enabled: bool`, allowing `knowledge.search` only when it is true, without `enabled_tools` or an enabled micro-app; `unknown_tools` still rejects `knowledge.search` in `enabled_tools`.

- [ ] **Step 1: Write failing tests:** `the tool is offered only when the chatbot has active knowledge`; `it is refused for a draft-only chatbot even if the model asks for it`; `it is scoped to the chatbot in the tool context`; `the result is delimited reference data and never changes the tools or permissions`; `existing micro-app tools behave as before` (one test per existing denial reason); `a query over 200 characters or with NUL is a validation error`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.** Compute `knowledge_enabled` once per reply in the supervisor's `respond`; build the `ToolContext` with the chatbot id; keep micro-app authorization unchanged.
- [ ] **Step 4: Run the full checks; commit** `feat(chatbot): add the knowledge search tool`. Risk: item 3 (shared tool contract); a differential check of the registry and supervisor against the base commit is part of this task.

### Task 6: The admin API and commands

**Files:**
- Create: `backend/src/app/chatbot/knowledge/{router,cli}.py`
- Modify: `backend/src/app/main.py`, `backend/src/app/chatbot/cli.py` (register the commands)
- Test: `backend/tests/chatbot/knowledge/{test_admin_api,test_cli}.py`

**Interfaces:**
- Consumes: T4 service, `chatbot.policy.require_member`, `current_user`, the shared 422 handler.
- Produces: `router` under `/workspaces/{workspace_id}/chatbots/{chatbot_id}/knowledge` with `POST /analyze` (`text/event-stream`, one `event:` and one JSON `data:` line per event), `GET /sources`, `GET /sources/{id}`, `PATCH` and `DELETE /sources/{id}/chunks/{chunk_id}`, `POST /sources/{id}/approve`, `POST /sources/{id}/discard-draft`, `DELETE /sources/{id}`; `install_error_handlers(app)`; commands `analyze-page --workspace-id --chatbot-id --url` (prints the events) and `approve-knowledge --workspace-id --chatbot-id --source-id`.

- [ ] **Step 1: Write failing tests** (dependency override for `current_user`, fake fetcher and model): `every route by role and member status` (non-member, invited, suspended, removed: `404`; viewer writes: `403`); `authorization runs before the body is read`; `analyze streams the events in order and the draft appears in GET sources`; `limits and in-progress answer normal HTTP errors before streaming starts`; `a client disconnect cancels the analysis and removes the draft`; `cross-workspace and cross-chatbot ids give 404`; `oversized or malformed bodies give 413 or 422 without echoing input`; `no page text in logs`; CLI: `analyze-page prints events and exits non-zero on error`, `approve-knowledge activates the draft`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement the router** (reuse the widget admin router's body-parsing helper if it generalizes cleanly, otherwise a small copy) **and the commands.**
- [ ] **Step 4: Run the full checks and the mutation checks** (no role check, no status check, search ignoring `active_revision`); commit `feat(chatbot): add the knowledge admin API`.
- [ ] **Step 5: Independent review of this slice** (see Delivery).

### Task 7: Docs and the end-to-end check

**Files:**
- Modify: `backend/README.md` (try it locally, new settings), `docs/roadmap.md`, `docs/decisions/0012-page-knowledge.md` (final details), the design document status
- Test: documented live run

- [ ] **Step 1: Live run.** Serve a test page from `localhost`, run a small local fake of the OpenAI-compatible endpoint (a few lines in the scratchpad, returning canned JSON; never the real key) with `LLM_BASE_URL` pointing at it, create a chatbot with a web channel for that origin, `analyze-page`, watch the events, approve, then ask the chatbot (or call the tool path) about a topic from the page and about one it does not cover. Remove the throwaway workspace and users afterwards.
- [ ] **Step 2: Update the docs**, including how to analyze a page from the dashboard API and the new `KNOWLEDGE_*` settings.
- [ ] **Step 3: Commit** `docs: document the page knowledge analyzer`.

---

## Delivery

About 2,500 authored lines, so six slices of one pull request each, each on its own issue and branch:

1. **T1:** storage, settings, ADR (risk: migration, item 1).
2. **T2-T3:** fetcher, reader, extractor (risk: security, item 2; independent review of the fetcher).
3. **T4:** service and the policy move (risk: tenant isolation, item 2).
4. **T5:** search tool and registry (risk: shared contract, item 3).
5. **T6:** admin API and commands (risk: authorization, item 2; independent review).
6. **T7:** docs and end-to-end check.
