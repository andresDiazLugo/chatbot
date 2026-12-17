# Workspaces, members and invitations API: design

Status: proposed. Date: 2026-12-17.

## Why

The dashboard cannot start: nothing over HTTP lets a user create a workspace, see the ones they belong to, manage their team or turn on a micro-app. A new account has no workspace to enter, and `INVITED` members exist in the data but nothing invites anyone. Today all of it is CLI only.

## Goals

- A signed-in user can create a workspace (becoming its owner), list the workspaces they belong to, and read or rename one.
- Members can be listed, have their role changed, and be removed; a member can leave.
- People join **by email invitation**: an owner or admin invites an address with a role, the person receives a one-time link, and accepts it after signing in (creating an account first if needed).
- Micro-apps can be listed (with their state) and enabled or disabled per workspace.
- All of it appears in `contracts/` from its first release.

## Non-goals

- Ownership transfer, archiving or deleting a workspace, suspending it (the lifecycle in `docs/architecture/02-tenancy-and-identity.md` stays future work).
- Adding an existing account directly by email, member limits per plan, and changing the plan.
- Platform-level administration (`admin-app`).

## Approaches considered

For **invitations**: **A** a new `workspace_invitations` table in the workspaces module (chosen: the invitee needs no account yet, and the token is stored only as a hash like the other one-time tokens); **B** reuse the identity one-time tokens (they belong to an existing user, so they cannot invite a stranger). For **who may do what**: **A** owner and admin both manage everyone (simple, but an admin could remove the owner or promote themselves); **B** (chosen) a small rule in one central policy, below.

## Rules

Roles in order: `OWNER` > `ADMIN` > `ADVISOR`, `TESTER`, `VIEWER`. Decided once, in a pure function of the module's `policy.py`, used by every route:

- The owner row cannot be changed, removed or invited: ownership never moves in this design, so a workspace always has an owner.
- `OWNER` manages every other member and may grant `ADMIN`. `ADMIN` manages only `ADVISOR`, `TESTER` and `VIEWER` and may grant only those. Nobody changes their own role.
- Any member may leave, except the owner. Other roles may read the member list but not change it.
- Invitations can grant `ADMIN`, `ADVISOR`, `TESTER` or `VIEWER`, never `OWNER`.
- Reading the workspace, members and micro-apps: any active member. Renaming the workspace, enabling micro-apps: `OWNER` and `ADMIN`. Non-members get `404 workspace_not_found`; a member without the right gets `403 forbidden`.

## Invitations

New table `workspace_invitations`: `id`, `workspace_id`, `email` (lowercased), `role`, `token_hash` (unique, SHA-256 of a `mhi_` token), `invited_by_user_id`, `created_at`, `expires_at` (7 days), `accepted_at`, `revoked_at`.

- Creating one sends a Spanish email (same helper and link style as identity) with `<web origin>/invitations#token=...`. The response never says whether the address has an account. An address that is already an active member, or already has a pending invitation, is a `409`; at most 50 pending invitations per workspace, so the endpoint cannot be used to send mail in bulk. The email is sent before the request commits, so a mail failure returns `502 mail_failed` and saves nothing (the owner can simply retry); this differs from identity's after-the-response sending because the caller here is an authenticated admin who needs to know.
- **Accepting** is `POST /invitations/accept` with the token, for a signed-in user whose **verified email equals the invitation's**. It creates the active membership with the invited role (or reactivates a removed one) and marks the invitation accepted, in one transaction; replays, expired, revoked and wrong-email tokens all answer the same `404 invitation_not_found`, so nothing leaks about who was invited.
- Pending invitations can be listed (never with the token) and revoked by whoever may manage that role.

## HTTP API

Module router `modules/workspaces/router.py`, tags `workspaces`, `members`, `invitations`, `microapps`. Bodies read through `read_json` and declared with `json_body`; writes commit; errors keep codes.

| Route | Does |
|---|---|
| `POST /workspaces`, `GET /workspaces` | create (caller is owner, plan `free`); list mine with my role |
| `GET`, `PATCH /workspaces/{id}` | read; rename and change timezone and locale (slug, currency and plan stay fixed) |
| `GET /workspaces/{id}/members` | members with name, email, role, status |
| `PATCH`, `DELETE /workspaces/{id}/members/{user_id}` | change role; remove (or leave, for oneself) |
| `POST`, `GET /workspaces/{id}/invitations`; `DELETE .../{invitation_id}` | invite; list pending; revoke |
| `POST /invitations/accept` | accept (authenticated, no workspace in the URL) |
| `GET /workspaces/{id}/microapps`; `PUT .../microapps/{key}` | the manifests with `enabled`; set `enabled` (unknown key `404`) |

Listing members needs the display name and email of each user: the workspaces module gets them from the identity module's contract, never by joining its tables.

## Delivery

Three pull requests, each with its tests, contract and docs:

1. **Workspaces and members:** the policy function, create, list, read, rename, member list, role change, remove and leave. Tests: every role against every route, cross-workspace guessed ids, the owner immutable, the admin limits, leaving.
2. **Invitations:** the table and its migration (additive), the email, create, list, revoke and accept. Tests: token stored hashed, expiry, replay, wrong email, already member, pending cap, mail failure, accept scoped to the invited address. Independent review (security).
3. **Micro-apps:** list and enable or disable, with the registry's keys.

## Risks

- Authorization is the whole point of this work (item 2): the policy lives in one function with a table-driven test over every role pair, and PR 2 gets an independent review.
- PR 2 adds a table and a migration (item 1), additive only.
- Accepting an invitation grants access: the email match, single use, expiry and the uniform 404 are tested one by one.
