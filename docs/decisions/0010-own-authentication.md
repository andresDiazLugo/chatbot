# ADR-0010: Our own authentication in the backend

- Status: Accepted
- Date: 2026-12-15
- Supersedes: [ADR-0003](0003-identity-provider.md)

## Context

The React dashboard and the Flutter app need login. ADR-0003 planned an external open source identity provider (Zitadel or Logto). After comparing them, the team chose to avoid running and integrating another service. With an external provider, every flow depends on a component we do not control, and two people would have to deploy, upgrade and secure it.

## Decision

Authentication is built inside the backend, in the `identity` module. The full design is in [the authentication design](../superpowers/specs/2026-12-15-own-authentication-design.md). In short:

- **Login:** email and password. Passwords are hashed with Argon2id (`argon2-cffi`) and follow the NIST SP 800-63B rules.
- **Sessions:** opaque random tokens, stored only as SHA-256 in PostgreSQL. They are not JWT, so revocation is immediate. They expire after 14 days without use and 60 days at most.
- **Clients:** browsers, including Flutter Web, get an `HttpOnly`, `Secure`, `SameSite=Lax` cookie protected by an `Origin` check. Native apps use the same token as a bearer header.
- **Email:** verification before the first login, and password reset by email. Both use single-use tokens.
- **Protection:** brute-force limits per account and per IP, in PostgreSQL. No response or timing reveals whether an email is registered. Every authentication event is audited without secrets.

## Alternatives

- **External provider (Zitadel, Logto):** mature flows and MFA included, but one more service to run and secure, and integration work on three clients.
- **Own authentication with JWT access and refresh tokens:** saves one indexed lookup per request, but revocation is delayed or needs a deny list, and signing keys must be managed.
- **One-time code by email instead of a password:** no passwords to store, but every login depends on email delivery.

## Consequences

- We own security fixes for authentication. The design follows OWASP's authentication, session and password storage cheat sheets, and its tests cover enumeration, throttling, token reuse and revocation.
- MFA (TOTP, then passkeys) and social login are not included. They are future work that the design leaves room for.
- Sending email needs an SMTP server. Development uses Mailpit. The production provider is chosen with hosting.
- The API, the dashboard and the Flutter web app must be served on the same site (one registrable domain) for the session cookie to work. This joins the open hosting decision.
