# Security baseline

## Security baseline

Security requirements apply from the first skeleton, not as a later hardening phase.

### Mandatory baseline

- HTTPS in all non-local environments.
- Strong authentication and MFA for privileged users.
- Centralized authorization and workspace scoping.
- Input validation at every external boundary.
- Output and log sanitization.
- Secrets encrypted at rest with keys managed separately.
- No secrets in prompts, logs, traces, analytics, or frontend bundles.
- Rate limiting and abuse controls.
- CSRF protection when cookie-based sessions are used.
- CORS allowlists; never use permissive wildcard settings with credentials.
- Secure cookies and session rotation.
- Dependency and container image scanning in CI.
- Database backups and restore tests.
- Audit logging for privileged and sensitive actions.
- Safe error responses that do not leak stack traces or credentials.
- Idempotency for sensitive operations and background jobs.
- SSRF protections for configurable integrations.
- Resource limits for external requests and model calls.
- Tenant isolation tests.

### LLM-specific security

- Treat prompt instructions as guidance, not authorization.
- Treat retrieved content and tool output as untrusted.
- Enforce tool allowlists and permissions in application code.
- Validate structured model output.
- Require confirmation for sensitive or irreversible actions when appropriate.
- Limit model context to the minimum necessary data.
- Do not expose hidden reasoning.
- Record structured decisions and operational metadata instead.

