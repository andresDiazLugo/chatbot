# ADR-0003: Identity provider

- Status: Superseded by [ADR-0010](0010-own-authentication.md)
- Date: 2026-12-14

## Context

The Flutter app and the React dashboard need login (OIDC, Authorization Code + PKCE). The provider must be open source and free to self-host. Keycloak was rejected for its operational weight on a two-person team.

WhatsApp users do not log in through the provider: WhatsApp delivers the sender phone number, which is stored as a `ContactIdentity`. For a WhatsApp-only MVP, no identity provider is strictly required yet.

## Candidates

| Provider | License (verify in repo before adopting) | Notes |
|---|---|---|
| Zitadel | AGPL-3.0 (changed from Apache-2.0 in 2025) | Multi-tenant organizations built in; single Go binary + PostgreSQL. AGPL obligations apply only if Zitadel itself is modified and offered as a service. |
| Logto | MPL-2.0 (community edition) | Developer-focused, organizations, prebuilt sign-in UI; Node + PostgreSQL. |
| Authentik | MIT core, separate enterprise license | Strong for SSO/proxy auth; less aimed at end-user CIAM. |
| Ory (Kratos + Hydra) | Apache-2.0, some features enterprise-only | Most flexible, most services to run. |

Both leading candidates (Zitadel, Logto) can reuse the existing PostgreSQL server.

## Decision

Pending. Proposed approach: defer the provider until the first screen that needs login (Flutter app or dashboard), then run a short spike with Zitadel and Logto covering: FastAPI token validation, Flutter PKCE flow, and dashboard session through the backend.

## Consequences

- The backend validates OIDC tokens through a small adapter so the provider can change.
- Workspaces, memberships, and permissions stay in the application database regardless of the provider.
