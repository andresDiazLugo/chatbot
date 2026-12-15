# Integrations and secrets

> Dynamic tools are part of the product core ([ADR-0008](../decisions/0008-chatbot-platform-core.md)) and arrive in pilot step 4: simple HTTP tools first, multi-step execution plans later. Tables: [06-data-model.md](06-data-model.md).
>
> Two kinds of credentials, two treatments: credentials the runtime must **send** (tenant API keys, bearer tokens, OAuth tokens) are **encrypted**; credentials the platform only **verifies** (API keys we issue to tenants for the `API` channel) are **hashed**.

## Tools, connections, and external integrations

Configurable tools and integrations are a core platform capability.

A tool must not be a hardcoded function that only one chatbot can call. It should be reusable by the conversation engine, UI, voice channel, automations, and other authorized callers.

Separate these concepts:

### 8.1 Connection Group

Represents how the platform connects to an external system.

Typical fields/configuration:

- Name and provider/type.
- Base URL.
- Authentication strategy.
- Default headers.
- Timeout and retry policy.
- Allowed domains/hosts.
- Workspace ownership.
- Secret references.
- Connection status and health metadata.

Authentication strategies may include:

- Public/no authentication.
- API key or single token.
- Static Bearer token.
- Expiring/rotating Bearer token.
- OAuth 2.0.
- Custom provider adapter when justified.

Never store plaintext credentials in ordinary connection configuration.

### 8.2 Tool Definition

Represents one operation exposed through a connection or internal service.

It may define:

- Name and description.
- Input and output schemas.
- HTTP method or internal handler.
- Path and query parameter mapping.
- Header mapping.
- Request body mapping.
- Timeout and retry behavior.
- Sync/async behavior.
- Required permissions.
- Allowed channels.
- Confirmation requirements.
- Enabled/disabled status.
- Version and publication state.

### 8.3 Execution Plan

Represents dependencies between operations.

Example:

```text
Search brand ──────┐
                   ├── Search compatible part ──┬── Get stock
Search model ──────┘                             └── Get price
```

Independent operations may execute in parallel. Dependent operations must wait for their prerequisites.

Use LangGraph capabilities for graph orchestration and parallel branches where appropriate, but keep reusable execution concerns behind an application/runtime boundary.

### 8.4 Tool Execution Runtime

Responsible for:

- Resolving and validating the tool definition.
- Checking caller permissions and channel policy.
- Resolving connection configuration and secrets.
- Validating inputs against schemas.
- Executing requests or internal handlers.
- Managing timeouts, retries, cancellation, and concurrency.
- Handling partial failures.
- Enforcing idempotency where relevant.
- Sanitizing outputs and errors.
- Publishing execution events.

### Legacy integration support

Some systems expose PHP or other legacy endpoints that are not REST APIs. The integration model should be flexible enough to support form-encoded requests, action/function parameters, custom headers, and non-REST response formats through controlled adapters.

Do not assume every integration is JSON REST.

### Channel policies

A tool may be enabled for some channels and disabled for others.

For example, an operation may be allowed from the visual dashboard but not from a voice interaction. Channel eligibility must be enforced by the backend, not merely described in prompts.

### Critical integration security

Configurable external requests introduce SSRF and data-exfiltration risks.

At minimum:

- Allow only approved URL schemes (normally HTTPS; HTTP only through an explicit controlled exception).
- Validate and restrict destination hosts.
- Block loopback, link-local, private, multicast, and cloud metadata ranges unless explicitly required and safely isolated.
- Revalidate DNS resolution and destination IPs to reduce DNS-rebinding risk.
- Handle redirects safely; do not blindly follow redirects to blocked destinations.
- Set connection, read, and total timeouts.
- Limit request and response sizes.
- Restrict methods and headers.
- Prevent credential leakage across hosts and redirects.
- Never permit a tool to access internal infrastructure merely because a tenant configured a URL.
- Log sanitized request metadata, never authorization headers or secret values.

## Secret Management

API keys, tokens, and external account credentials must be encrypted because the runtime needs to recover them to make authorized requests.

Do not hash credentials that must later be used. Hashing is one-way; encryption is reversible.

### Encryption baseline

AES-256-GCM is an appropriate authenticated-encryption algorithm.

A versioned representation such as:

```text
enc:v1:<base64-payload>
```

is acceptable only if the payload format is precisely specified and includes all required cryptographic metadata.

The storage representation must preserve, either inside the encoded payload or as separate columns:

- Ciphertext.
- Nonce/IV (unique for each encryption under a given key).
- Authentication tag (if not included in the ciphertext representation).
- Encryption format/version.
- Key identifier/version.
- Wrapped data-encryption key when using envelope encryption.

Never reuse a nonce with the same AES-GCM key.

### Key management

Preferred direction: envelope encryption.

1. A Key Encryption Key (KEK) is held by a dedicated KMS or equivalent protected key-management system.
2. Generate a unique Data Encryption Key (DEK) for a secret or an appropriately defined encryption unit.
3. Encrypt the secret using AES-256-GCM and the DEK.
4. Encrypt/wrap the DEK using the KEK.
5. Store ciphertext and wrapped DEK in PostgreSQL.
6. Decrypt only inside the trusted execution service when required.

AWS KMS is a natural candidate if the platform is deployed on AWS. The team must evaluate cost, operational burden, key policies, and portability before committing.

### Secret handling rules

- Never return the complete secret after it has been saved.
- A masked prefix/suffix may be shown as a user recognition label, but it is not a security control.
- Never send secrets to an LLM.
- Never write secrets to logs, traces, analytics, error reports, or execution inspector payloads.
- Restrict decryption to the minimum set of backend components.
- Use least-privilege KMS permissions.
- Audit creation, replacement, rotation, deletion, and privileged access.
- Support credential rotation and revocation.
- Separate secrets by workspace and enforce tenant isolation.
- Do not store the KEK alongside ciphertext in PostgreSQL or source control.

### Secret Vault boundary

Create an application service/interface such as `SecretProvider` or `SecretVault`. Connection and tool code should request a secret by reference; they should not know how the secret is encrypted or where the master key lives.
