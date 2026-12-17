# Workspaces, Members and Invitations API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the dashboard create and manage workspaces, their members, email invitations and enabled micro-apps over HTTP.

**Architecture:** Three pull requests. The `workspaces` module gets a `policy.py` (pure role rules), a `router.py` and the service functions behind it; invitations add one table and use `shared/mail.py` and the identity contract. Other modules keep using only `contract.py`.

**Tech Stack:** Python 3.13, FastAPI, Pydantic v2 strict `Contract`, SQLAlchemy 2 async, Alembic, pytest (`-m integration` for API tests).

**Spec:** `docs/superpowers/specs/2026-12-17-workspaces-members-api-design.md`

## Global Constraints

- Authorization is decided in one place: `workspaces/policy.py`. Routers call it before reading the body; non-members get `404 workspace_not_found`, members without the right get `403 forbidden`.
- Every query is scoped by `workspace_id`; a guessed id from another workspace is a 404.
- Bodies: `read_json(request, Model, MAX)` and `openapi_extra=json_body(Model)` (see `chatbot/request_body.py`); every write calls `await session.commit()` after the service call (the session dependency does not commit); errors keep their `code` and are registered with an `install_error_handlers`.
- Run `make contracts` and commit `contracts/` in each PR; `tests/test_api_contract.py` lists operations without a body in `WITHOUT_BODY`.
- The workspaces module reads user names and emails only through the identity contract (add a contract function, never join `users`).
- Never use real credentials; email goes through the `Mailer` protocol (a fake in tests).
- Checks from `backend/`: `uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest && uv run pytest -m integration`. Code, tests, docs and commits in English (invitation emails are Spanish, like identity's). Commits end with `Refs #N`.

## Review Focus

- Admin tries to change, remove or invite the owner or another admin, or to grant ADMIN: refused (Task 1 policy table test).
- A member changes their own role, or the owner leaves: refused (Task 1).
- Accept with another account's token, an expired, a used or a revoked one: all the same `404 invitation_not_found`, no membership created (Task 2).
- Invitation to an address that is already a member or already invited, and the 50-pending cap (Task 2).
- A removed member re-invited gets their membership reactivated, not a duplicate row (Task 2).

---

### Task 1: Workspaces and members (PR 1)

**Files:**
- Create: `backend/src/app/modules/workspaces/policy.py`, `backend/src/app/modules/workspaces/router.py`, `backend/tests/modules/workspaces/test_policy.py`, `backend/tests/modules/workspaces/test_api.py`
- Modify: `backend/src/app/modules/workspaces/{contract.py,service.py}`, `backend/src/app/modules/identity/contract.py` (a `list_users_by_ids(session, ids) -> list[UserInfo]` with display name and email), `backend/src/app/main.py`, `backend/tests/test_api_contract.py`, `contracts/` (generated), `backend/README.md`, `docs/architecture/02-tenancy-and-identity.md`

**Interfaces:**
- Produces in `policy.py`: `ASSIGNABLE = {ADMIN, ADVISOR, TESTER, VIEWER}`; `can_manage(actor: WorkspaceRole, target: WorkspaceRole) -> bool` (OWNER manages all but OWNER; ADMIN manages ADVISOR, TESTER, VIEWER; others nothing); `can_grant(actor, role) -> bool`; `require_member(session, user, workspace_id, *, write) -> MembershipInfo` returning the caller's membership.
- Produces in contract/service: `create_workspace_for(session, user_id, data: CreateWorkspaceRequest) -> WorkspaceInfo` (caller becomes OWNER, plan `free`, slug taken error `409`); `list_my_workspaces(session, user_id) -> list[WorkspaceSummary]` (workspace plus my role, active memberships only); `update_workspace(session, workspace_id, data: UpdateWorkspace) -> WorkspaceInfo` (name, timezone, locale); `list_members(session, workspace_id) -> list[MemberInfo]` (user id, display name, email, role, status); `change_role(session, workspace_id, actor_role, user_id, role) -> MemberInfo`; `remove_member(session, workspace_id, actor, user_id) -> None` (sets status `REMOVED`).
- Routes: `POST /workspaces` (201), `GET /workspaces`, `GET`/`PATCH /workspaces/{id}`, `GET /workspaces/{id}/members`, `PATCH`/`DELETE /workspaces/{id}/members/{user_id}`.

- [ ] **Step 1: Failing tests** `test_policy.py`: a table-driven test over every (actor, target) role pair for `can_manage` and every (actor, role) for `can_grant`, matching the spec's rules; the owner is never manageable and OWNER is never assignable.
- [ ] **Step 2: Failing API tests** `test_api.py` (fixtures like `tests/chatbot/test_admin_api.py`, including the commit counter): create makes the caller OWNER and a taken slug is 409; list returns only my active workspaces with my role; every role reads, only OWNER and ADMIN rename; non-members and non-active members get 404 everywhere; a guessed workspace id is 404; members list shows name, email, role; ADMIN cannot change or remove OWNER or ADMIN, cannot grant ADMIN; OWNER can; nobody changes their own role; a member leaves with `DELETE` on themself and the owner cannot; each write commits once, reads never; invalid bodies are 422 without echoing input; each write route is covered by the body cap.
- [ ] **Step 3:** Run and see them fail.
- [ ] **Step 4: Implement** the policy, service functions, contract wrappers and router; register router and error handlers in `main.py`; reuse `read_json`/`json_body` as in the chatbot router.
- [ ] **Step 5:** `make contracts`; update `test_api_contract.py` expectations; document in the backend README and the tenancy doc.
- [ ] **Step 6:** All checks, mutate each policy comparison and each commit once, commit `feat(workspaces): add the workspaces and members API`.

### Task 2: Invitations (PR 2)

**Files:**
- Create: `backend/src/app/modules/workspaces/invitations.py`, `backend/src/app/modules/workspaces/emails.py`, `backend/migrations/versions/<rev>_add_workspace_invitations.py`, `backend/tests/modules/workspaces/test_invitations.py`
- Modify: `backend/src/app/modules/workspaces/{models.py,contract.py,router.py}`, `backend/src/app/modules/identity/contract.py` (a function returning the caller's verified email), `backend/tests/migrations/` (the migration test), `contracts/`, docs

**Interfaces:**
- Consumes: `policy.can_manage`, `policy.can_grant`, `shared.mail.Mailer`/`get_mailer`, `Settings.public_web_url`, the identity verified-email lookup.
- Produces: table `workspace_invitations` (columns in the spec; unique `token_hash`; partial unique index on `(workspace_id, email)` where `accepted_at` and `revoked_at` are null); `invite(session, mailer, settings, workspace_id, actor, email, role) -> InvitationInfo`; `list_invitations(session, workspace_id) -> list[InvitationInfo]` (never the token); `revoke_invitation(session, workspace_id, actor, invitation_id)`; `accept_invitation(session, user, token) -> MembershipInfo`. Routes: `POST`/`GET /workspaces/{id}/invitations`, `DELETE .../{invitation_id}`, `POST /invitations/accept`. Errors: `invitation_not_found` 404, `invitation_already_exists` 409, `member_already_exists` 409, `too_many_invitations` 422.

- [ ] **Step 1: Failing tests** `test_invitations.py`: invite stores only the token hash (no plain token in the table or logs); email carries `<public_web_url>/invitations#token=mhi_…` and is sent once; roles that cannot be granted, existing member, duplicate pending, 50-pending cap; list never exposes the token; revoke follows `can_manage`; accept with the right verified email creates an ACTIVE membership with the invited role and marks it accepted in one transaction; wrong email, expired, used, revoked and unknown tokens all give the same 404 and create nothing; a removed member re-invited is reactivated (one row); the response of invite is identical for an email with and without an account; mail failure leaves the invitation and returns the generic 502; the migration applies and rolls back.
- [ ] **Step 2:** Run and see them fail.
- [ ] **Step 3: Implement** the model, migration (autogenerate then review: additive only), service, email builder (copy identity's `_message` shape), routes; token from `secrets.token_urlsafe(32)` with `mhi_` prefix hashed with SHA-256 (reuse `identity.tokens` through a contract function if it exposes one, otherwise a four-line local helper).
- [ ] **Step 4:** `make contracts`, docs, all checks, mutate the email comparison, the expiry check, the single-use check and the uniform 404.
- [ ] **Step 5:** Independent security review (Mixto mode), live run with a throwaway workspace and Mailpit-free fake mailer; commit `feat(workspaces): invite members by email`.

### Task 3: Micro-apps (PR 3)

**Files:**
- Modify: `backend/src/app/modules/workspaces/{contract.py,service.py,router.py}`, `backend/tests/modules/workspaces/test_api.py`, `contracts/`, docs

**Interfaces:**
- Consumes: `registry.get_registry().manifests()` for the keys and names (through a small provider the router receives, so the workspaces module never imports the chatbot or micro-apps), `enable_microapp`, `list_enabled_microapps`.
- Produces: `set_microapp_enabled(session, workspace_id, key, enabled: bool) -> None`; routes `GET /workspaces/{id}/microapps` (`key`, `name`, `enabled`) and `PUT /workspaces/{id}/microapps/{key}` body `{enabled: bool}`; unknown key `404 microapp_not_found`.

- [ ] **Step 1: Failing tests:** every member lists, only OWNER and ADMIN set; unknown key 404; enabling twice is idempotent; disabling hides its tools from `available_tools` for that workspace; cross-workspace isolation; commit counts.
- [ ] **Step 2:** Run, implement, `make contracts`, docs, all checks, mutate, commit `feat(workspaces): enable micro-apps over HTTP`.
