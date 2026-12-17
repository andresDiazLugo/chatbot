# Tenancy, identity and authorization

## Workspace and tenancy model

A user account may belong to multiple workspaces and may have a different role in each one.

Examples:

- `Personal`
- `My business`
- `Shared project`
- Any custom name selected by the user

A workspace is the main tenant boundary for business data.

### Workspace-owned resources

Unless a future product decision explicitly defines otherwise, the following resources belong to a workspace:

- Members and memberships.
- Workspace settings and preferences.
- Enabled micro-apps and their configuration.
- Assistants and instruction configuration.
- Contacts and external contact identities.
- Conversations and conversation executions.
- Connection groups and tool definitions.
- Secrets and credentials.
- Human handoff requests and advisor assignments.
- Automations and scheduled jobs.
- Workspace-level audit events and operational configuration.

### Tenant isolation rules

1. Every tenant-owned record must have a `workspace_id`, directly or through a clearly defined parent relationship.
2. Every application use case must establish the active workspace from a trusted, authenticated context.
3. Never trust a `workspace_id` supplied by the client without checking the authenticated user's membership and permissions.
4. Every repository query must be scoped to the active workspace when accessing tenant-owned data.
5. Do not rely on frontend filtering for isolation.
6. Cross-workspace access must be an explicit, audited platform operation.
7. Background jobs must carry an explicit workspace context and validate it before processing.
8. Cache keys, object-storage paths, event streams, and search indexes must include tenant boundaries where applicable.
9. Tests must cover cross-tenant access attempts, including guessed IDs and indirect relationships.

**Recommended defense in depth:** evaluate PostgreSQL Row-Level Security after the initial data-access patterns are established. Application-level tenant scoping remains mandatory even if RLS is enabled.

### Workspace lifecycle

Plan for:

- Create, rename, and archive workspace.
- Invite and remove members.
- Change member roles.
- Transfer ownership with explicit confirmation.
- Suspend workspace.
- Delete workspace with a defined retention/deletion policy.

Workspace type (`PERSONAL`, `BUSINESS`, etc.) is metadata or a template choice, not an authorization mechanism.

## Identity, authentication, authorization, and roles

These are separate concerns.

- **Authentication:** establish who the user is.
- **Authorization:** determine what that user can do in the active workspace.
- **Membership:** represent a user's participation in a workspace.
- **Platform authority:** privileges that apply across the entire platform.

### Authentication direction

Authentication is built in the backend's `identity` module ([ADR-0010](../decisions/0010-own-authentication.md)): email and password hashed with Argon2id, opaque sessions stored hashed in PostgreSQL, email verification and password reset, and brute-force limits. The full design is in [the authentication design](../superpowers/specs/2026-12-15-own-authentication-design.md).

Channel identities are separate from login identities. A WhatsApp user is identified by the sender phone number that WhatsApp delivers on the webhook; this is a `ContactIdentity`, not a login. Logins are for the Flutter app and the React dashboard. Linking a phone identity to an application user requires an explicit verification step (for example a one-time code), never an automatic match.

Authentication only establishes who the user is. The application database remains the source of truth for:

- Workspaces.
- Memberships.
- Application roles and permissions.
- Contacts.
- Conversations.
- Micro-app access.
- Business-level authorization.

Membership and permissions can change and are checked by the backend on every request, never cached in a token.

### Client session direction

- Browsers (the React dashboard and Flutter Web): an `HttpOnly`, `Secure`, `SameSite=Lax` session cookie, with an `Origin` check on state-changing requests. Never store tokens in browser local storage.
- Flutter native (later): the same session token as a bearer header, kept in platform-secure storage.
- The API resolves the session, then the application user, then the workspace membership.

### Platform role

#### `SUPERADMIN`

A platform-level role, not a workspace role.

Responsibilities may include:

- Platform-wide workspace and account administration.
- Subscription and plan administration.
- Platform configuration.
- Authorized support and incident investigation.
- Global operational metrics.
- Suspension or recovery operations.

Security requirements:

- Never assignable by workspace administrators.
- Strong MFA required.
- Sensitive actions require audit records.
- Access to customer conversations, secrets, or personal data must be restricted to a legitimate support/security purpose and audited.
- Superadmin visibility does not mean secrets should be displayed in plaintext.
- Prefer just-in-time access and break-glass procedures for highly sensitive operations.

### Workspace roles

Initial predefined roles:

| Role | Main responsibility |
|---|---|
| `OWNER` | Owns the workspace and controls ownership, critical settings, and lifecycle |
| `ADMIN` | Manages workspace configuration, members, assistants, tools, and connections |
| `ADVISOR` | Handles conversations transferred from the assistant to a human |
| `TESTER` | Tests assistants in a separated testing environment |
| `VIEWER` | Reads explicitly authorized dashboards and operational information |

The maximum of three administrators used in a previous product should be a plan/configuration rule, not a hardcoded database limitation.

### Permission-based authorization

Roles are bundles of permissions. Avoid scattering checks such as `if user.role == "ADMIN"` throughout the codebase.

Example permission names:

```text
workspace.read
workspace.settings.manage
workspace.members.read
workspace.members.invite
workspace.members.manage
workspace.ownership.transfer

assistant.read
assistant.configure
assistant.test
assistant.publish

conversation.read
conversation.reply
conversation.assign
conversation.close

handoff.read
handoff.accept
handoff.assign
handoff.close

connection.read
connection.create
connection.update
connection.delete
secret.rotate

execution.read
execution.inspect
execution.export
```

The list is illustrative and must be refined alongside actual use cases.

Implement a centralized authorization policy/service. Check permissions in application use cases, not only in HTTP routes or frontend components.

### Membership model

A `WorkspaceMember` (or `Membership`) is a first-class entity, not merely a `role` column on `users`.

It should support:

- `user_id`
- `workspace_id`
- `role_id` or equivalent role reference
- status (`INVITED`, `ACTIVE`, `SUSPENDED`, `REMOVED`)
- invitation metadata
- invited/created timestamps
- inviter reference
- optional team assignment later

A user can be `ADMIN` in one workspace and `VIEWER` in another.

### Member management in the API

The rules are one pure policy (`modules/workspaces/policy.py`), decided once and used by every route. The owner is immutable (ownership does not move), so a workspace always has one. The owner manages everyone and may grant `ADMIN`; an `ADMIN` manages and grants only `ADVISOR`, `TESTER` and `VIEWER`; nobody changes their own role; any member except the owner may leave. Details: `docs/superpowers/specs/2026-12-17-workspaces-members-api-design.md`.

### Billable seats

Do not assume every workspace member consumes a paid seat.

Keep membership separate from billing entitlements. Plans should define which roles or member categories count toward limits. This is especially relevant for advisors and testers.

**OPEN:** finalize seat rules, role-specific limits, and whether owner counts as an admin seat.

