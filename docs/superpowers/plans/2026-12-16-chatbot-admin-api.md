# Chatbot Admin API and Prompt Sections Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the dashboard create, edit, version and publish a chatbot over HTTP, with a prompt made of fixed platform sections.

**Architecture:** Two pull requests. First, `ChatbotConfig` gains `prompt: PromptSections` and one function renders the system prompt. Second, a thin router over the existing `chatbot/service.py` plus `list_chatbots`, with the same authorization pattern as `widget/admin_router.py`.

**Tech Stack:** Python 3.13, FastAPI, Pydantic v2 strict `Contract`, SQLAlchemy 2 async, pytest (`-m integration` for API tests).

**Spec:** `docs/superpowers/specs/2026-12-16-chatbot-admin-api-design.md`

## Global Constraints

- Every service call is scoped by `workspace_id`; roles via `policy.require_member(session, user, workspace_id, write=...)`; non-members get 404 `workspace_not_found`, read-only members get 403 on writes.
- Bodies read with `read_json(request, Model, MAX_BODY_BYTES)`, 64 KiB cap (`chatbot/request_body.py`).
- Contract change is additive: old stored configs (no `prompt` key) must still validate; `instructions` stays, optional, max 8000.
- After the API changes, run `make contracts` and commit `contracts/` (a test fails otherwise).
- Never use the real OpenAI key; live checks use a local fake endpoint.
- Checks from `backend/`: `uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest && uv run pytest -m integration`.
- Code, tests, docs and commits in English; commits end with `Refs #N`.

## Review Focus

- A guessed chatbot id from another workspace on every route: 404, never data (test in Task 2).
- Publishing with no draft, and saving a draft with unknown tools: the existing error codes, not 500 (Task 2).
- A config with every section empty and no `instructions`: rejected (Task 1).
- Sections containing markdown or fake headings (`## Rules`) cannot reorder or hide platform sections: the render uses fixed titles in fixed order (Task 1).
- Body over 64 KiB, including chunked without content-length (Task 2).

---

### Task 1: Prompt sections (PR 1)

**Files:**
- Create: `backend/src/app/chatbot/prompt.py`, `backend/tests/chatbot/test_prompt.py`
- Modify: `backend/src/app/chatbot/config.py`, `backend/src/app/chatbot/supervisor.py` (line using `run.config.instructions`), `backend/src/app/chatbot/cli.py` (version preview), `backend/tests/chatbot/test_config.py`, `backend/tests/chatbot/test_supervisor.py`, `backend/README.md`, `docs/architecture/03-conversation-engine.md`

**Interfaces:**
- Produces: `PromptSections(Contract)` with `role: str = ""` (max 1000), `tone: str = ""` (500), `business: str = ""` (3000), `rules: str = ""` (2000); `ChatbotConfig.prompt: PromptSections = PromptSections()`; `ChatbotConfig.instructions: str = Field(default="", max_length=8000)`; `render_system_prompt(config: ChatbotConfig) -> str` in `chatbot/prompt.py`.

- [ ] **Step 1: Failing tests** in `test_config.py`: a config with only `prompt.role` is valid; with nothing at all raises; a stored config dict without `prompt` validates (old shape); each section's max length is enforced; unknown section key is rejected.
- [ ] **Step 2: Failing tests** in `test_prompt.py`: output order is role, tone, business, rules, additional instructions with fixed titles; empty sections are skipped; a `rules` text containing `## Role` does not change the order; the same config always renders the same string.
- [ ] **Step 3: Failing test** in `test_supervisor.py`: the first system message sent to the model equals `render_system_prompt(config)` and a config with only `instructions` renders that text.
- [ ] **Step 4:** Run them and see them fail.
- [ ] **Step 5: Implement** `PromptSections`, the `ChatbotConfig` changes and the "at least one non-empty text" validator in `config.py`; `render_system_prompt` in `prompt.py` (titles are constants, content is inserted as is); supervisor and CLI preview use it.
- [ ] **Step 6: Docs** describing the sections in the conversation-engine doc and README.
- [ ] **Step 7:** Run all checks, mutate the order and the skip-empty logic once each to confirm tests catch them, commit `feat(chatbot): build the prompt from fixed sections`.

### Task 2: Admin API (PR 2)

**Files:**
- Create: `backend/src/app/chatbot/admin_router.py`, `backend/tests/chatbot/test_admin_api.py`
- Modify: `backend/src/app/chatbot/service.py`, `backend/src/app/chatbot/repository.py`, `backend/src/app/chatbot/contract.py` (re-export), `backend/src/app/main.py`, `backend/tests/chatbot/test_service.py`, `contracts/` (generated), `backend/README.md`, `docs/architecture/09-frontend.md`

**Interfaces:**
- Consumes: `service.create_chatbot`, `get_chatbot`, `list_versions`, `save_draft`, `restore_version`, `publish_draft` (existing signatures), `policy.require_member`, `read_json`, `install_error_handlers` pattern from `widget/admin_router.py`.
- Produces: `service.list_chatbots(session, workspace_id) -> list[ChatbotInfo]` (not archived, newest first; one `ChatbotRepository.list_not_archived`); router `router = APIRouter(prefix="/workspaces/{workspace_id}/chatbots", tags=["chatbots"])` with `list_chatbots`, `create_chatbot` (201), `get_chatbot`, `list_versions`, `save_draft` (`PUT /{id}/draft`, body `ChatbotConfig`), `restore_version` (`POST /{id}/versions/{n}/restore`), `publish_chatbot` (`POST /{id}/publish`).

- [ ] **Step 1: Failing service test:** `list_chatbots` returns only this workspace's non-archived chatbots.
- [ ] **Step 2: Failing API tests** (fixtures like `tests/chatbot/widget/test_admin_api.py`): owner and admin write, viewer reads and gets 403 on writes, non-member and inactive member get 404 everywhere; a chatbot id from another workspace is 404 on every route; create then save draft then publish returns versions in order; publish without draft returns its error code; unknown tool returns 422/its code; restore of a missing version is 404; body over 64 KiB (also chunked) is 413; the author recorded on versions is the caller; each write commits (count commits as in the knowledge admin tests).
- [ ] **Step 3:** Run and see them fail.
- [ ] **Step 4: Implement** the repository method, the service function, the router (authorize before reading the body), register it and its error handlers in `main.py`. Map error codes as in `widget/admin_router.py`, adding `NoDraftToPublishError`, `UnknownToolsError`, `ChatbotVersionNotFoundError`.
- [ ] **Step 5:** `make contracts`, commit the result; docs.
- [ ] **Step 6:** All checks, a mutation pass over the authorization and scoping lines, an independent review (security item 2), then commit `feat(chatbot): add the chatbot admin API`.
- [ ] **Step 7: Live check** against a local fake model endpoint: create, edit sections, publish, chat, confirm the model receives the rendered sections.
