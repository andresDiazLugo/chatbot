# Product

## Register

brand

## Users

**Platform Staff / Super Admin** (internal dashboard): authorized platform operators who manage organizations, subscriptions, miniapp availability, AI providers, usage, and system health. They need precise controls, auditability, and operational clarity. Access is restricted according to role.

**Organization Owners / Admins** (organization dashboard): business owners and administrators who configure their intelligent assistant, activate miniapps, connect communication channels, and manage business operations. They need simple onboarding and clear control over automation without technical expertise.

**Organization Staff** (organization dashboard): employees who manage appointments, products, contacts, and conversations according to their assigned permissions. They need fast, reliable operational tools.

**Visitors / Customers** (public chat and embedded widget): people who ask questions, discover services or products, book appointments, and interact with a business. They need natural conversations, trustworthy information, and simple interactions without mandatory account registration. Identity verification is required when accessing protected customer information or performing sensitive operations.

## Product Purpose

**MicroHub-bot** is a multi-tenant SaaS platform that enables businesses to create, configure, and operate an intelligent assistant capable of answering questions and performing real business operations through modular miniapps.

Each organization has one assistant with independently configurable capabilities. Organizations activate only the miniapps they need, such as appointments, products, and business knowledge. The assistant uses authorized tools to interact with actual business data rather than inventing prices, availability, or operation results.

The initial product provides a public chat link and an embeddable website widget. Future communication channels, including WhatsApp, can connect to the same assistant and business services.

Success looks like: businesses spend less time answering repetitive questions and managing routine operations, while customers receive accurate information and complete tasks through a simple conversational experience.

## Value Proposition

- One configurable assistant for each organization.
- Modular business capabilities without custom development for every customer.
- A combination of conversational AI and practical business management tools.
- Interactive chat experiences that allow customers to complete tasks, not just receive text responses.
- Shared business data across administrative interfaces and supported communication channels.
- A subscription-based product that can grow with the needs of each business.

## Product Surfaces

- **Platform Admin:** internal management of organizations, subscriptions, miniapps, usage, and platform operations. The backend API is built with FastAPI; the MVP admin interface will use a FastAPI-compatible solution if needed.
# Organic Driven Development (ODD)

ODD is Lumina's development workflow. Start with the authorized outcome and existing code, then add
only the planning, delegation, and verification the work needs. It replaces the mandatory SDD
proposal/apply/archive cycle; it does not remove requirements, tests, or human control.

## Workflow

1. **Authorize.** Establish the requested outcome, scope, and non-goals. Investigation, explanation,
   review, and planning requests stay read-only with respect to implementation. If change intent is
   ambiguous, ask one focused question and wait.
2. **Explore.** Read [AGENTS.md](../AGENTS.md), [STYLEGUIDE.md](../STYLEGUIDE.md), relevant code, and
   applicable product, design, database, and constitution documentation. Read existing feature
   requirements when resuming work; do not infer current behavior from old checkboxes alone.
3. **Resolve uncertainty.** Ask only for consequential unresolved product decisions. Use research or
   a bounded read-only exploration when a named uncertainty needs evidence. Do not require an
   interview or proposal approval when implementation is already authorized and understood.
4. **Classify.** Small work is understood, has contained risk, and can be resumed from the request
   and diff alone. Implement it inline without mandatory tracking files, subagents, or commits.
   Larger work needs durable tracking when the resume test fails. High-risk work requires explicit
   risk assessment and independent verification, not merely more documents.
5. **Track when needed.** Before implementing large work, create or reconcile
   `odd/tasks/<feature-name>.md` using the structure below and project it into the available task
   tracker. If memory is available, mirror it under `odd/<feature-name>/tasks`; the file remains
   authoritative. Do not require the former `spec.md` / `plan.md` / `tasks.md` trio or EARS template.
6. **Implement and verify incrementally.** Work in reviewable units within the authorized scope.
   Mark a task in progress before starting it and complete only after observing its outcome and
   applicable checks. Update the document, memory mirror, and visible tracker after transitions.
   Continue authorized work without asking permission at every task boundary. Stop for a real
   blocker, required consent, unavailable proof, or the user's explicit stop.
7. **Close.** Review the diff against the request and applicable standards. Report the outcome,
   verification commands/results, skipped or failed checks, risks, and any decision needed. Never
   report incomplete or unverified work as finished.

## Tracking structure for large work

Use English technical content and preserve the user's exact requirements in their original language.
Start with a two- or three-line header, then keep these sections in this order:

```markdown
# <Feature name>

<Authorized objective and current state.>

## Specs

- S1: "<User's exact requirement, error message, or example, verbatim>"

## Tasks

- T1 | S1 | route: inline or named worker | status: pending | commit: pending — <Outcome>

## Log

- L1: "<Original user request, verbatim>"
- L2: <Later user correction, decision, verification evidence, or blocker>
```

Append requirement changes verbatim to the log, update only affected specs, and reopen only affected
tasks. Record actual commits and checks as evidence; never invent them. Do not commit unless the user
asks or the active harness explicitly authorizes large-work commits. Push, PR, merge, deployment, and
destructive actions require their own authorization.

## Delegation and verification

- The parent remains responsible for scope, routing, test importance, findings, and delivery.
- Use subagents for bounded work that genuinely benefits from delegation, not for every small task.
  Give writers narrow allowed edit surfaces. Parallel writers require disjoint surfaces or isolation.
  Hand off large work by document, task, and spec IDs; workers read through `## Tasks`, reviewers read
  the entire document. Without a task document, include the original request verbatim.
- Decide test importance before delegation using [AGENTS.md](../AGENTS.md). High-importance behavior
  changes use test-first development when runnable: observe RED, implement GREEN, then refactor.
  Low-importance documentation or cosmetic work needs proportionate structural or visual checks,
  not artificial tests. Existing relevant tests still apply.
- When delegation is warranted, use available test, implementation, and read-only quality roles in
  that order as applicable. If a role is unavailable, report that fact and use an honest inline
  fallback where safe; never claim a missing review occurred.
- Review quality at closure. UI review uses the `impeccable` skill and checks accessibility,
  responsiveness, and light/dark themes. Security, data integrity, shared contracts, concurrency,
  delivery/environment changes, or regressions without effective tests require independent
  verification. Report unavailable required proof as a blocker needing a decision.
- Run the most specific applicable checks and `git diff --check`. Native review is separate from
  functional verification: honor the user-owned review switch and provider-issued consent. Do not
  enable it automatically or turn it into a per-task ceremony.

## Commands

Cursor and OpenCode provide the same entry points; ordinary requests also follow this workflow:

| Command                           | Purpose                                                             |
| --------------------------------- | ------------------------------------------------------------------- |
| `/odd-plan <scope>`               | Explore and plan only; create a tracking document only when needed. |
| `/odd-apply <scope-or-task-file>` | Implement authorized scope and verify each work unit.               |
| `/odd-close <scope-or-task-file>` | Review evidence and report completion or concrete blockers.         |

Planning does not authorize implementation. Closing does not authorize publishing, mark unfinished
work complete, or move/delete historical feature folders.

## Existing SDD and OpenSpec artifacts

Keep `spec/features/` and `openspec/` intact as historical context and sources of unfinished
requirements. Existing statuses are not reset by this workflow change. Before resuming a feature,
reconcile its requirements and evidence with the current code and request; if large, link them from
its ODD task document and carry forward unfinished scope explicitly. Do not bulk-convert, archive,
or discard requirements. New work follows ODD; the legacy template is optional reference only.
- **Organization Dashboard:** assistant configuration, conversations, contacts, analytics, channel management, miniapp marketplace, business operations, team, and subscription settings.
- **Public Chat:** a dedicated shareable web interface for each organization's assistant.
- **Embedded Widget:** the same assistant integrated into an organization's website.
- **Future Channels:** WhatsApp and other supported messaging integrations, with channel-appropriate interactions.

## Core Product Concepts

### Modular Miniapps

Miniapps provide business capabilities that organizations can activate or deactivate independently. Active miniapps expose authorized management interfaces and AI tools. Deactivation prevents new operations while preserving existing data and allowing necessary management of outstanding commitments.

### Intelligent Assistant

The assistant understands customer intent, answers questions using available business information, and invokes authorized tools when needed. Business rules, permissions, and operation results are enforced by the backend, not by the language model alone.

### Generative UI

The web chat can render predefined interactive components such as calendars, service selectors, product cards, forms, and confirmation screens. Components use validated structured data and never execute arbitrary AI-generated code.

### Customer Identity

Customers can start conversations anonymously. Contact information is collected only when necessary. Protected records and sensitive operations require appropriate identity verification and authorization. Conversations remain isolated, and customer identities may be linked across channels only through secure verification.

### MiniApp Advisor

A proposed AI-powered advisor recommends available miniapps based on the organization's business needs. Recommendations require administrator approval before activation.

## Brand Personality

Modern. Intelligent. Approachable. Minimalist. Trustworthy.

Reference feel: product-led SaaS interfaces with clear typography, restrained colors, generous spacing, subtle depth, and practical interactive components. The product should communicate intelligence through useful behavior rather than futuristic decoration. Administrative tools should feel efficient; customer conversations should feel natural and welcoming.

## Anti-references

- **Generic AI aesthetics:** excessive gradients, glowing orbs, neon effects, and decorative robot imagery that distract from real functionality.
- **Dense administrative interfaces:** crowded dashboards, excessive metrics, and complicated navigation.
- **Configuration overload:** forcing business owners to understand prompts, agents, models, or technical infrastructure before receiving value.
- **Chat-only limitations:** forcing customers to complete complex tasks through long text exchanges when interactive components are more effective.
- **Uncontrolled automation:** executing sensitive actions without appropriate authorization, validation, or confirmation.
- **Misleading feedback:** presenting simulated, pending, or failed operations as successful.
- **Inconsistent experiences:** unrelated visual patterns and terminology across dashboards, miniapps, and public chat.

## Design Principles

1. **Business value first** — prioritize completed customer tasks and reduced operational effort over decorative AI features.
2. **Product is the hero** — demonstrate real interfaces, workflows, and business outcomes.
3. **Modular by design** — expose only enabled capabilities and relevant navigation to each organization.
4. **Conversational simplicity** — use clear language and interactive components when they reduce friction.
5. **Trust through accuracy** — use verified business data and communicate uncertainty, errors, and operation status honestly.
6. **Operational clarity** — dashboards prioritize speed, readable information, predictable controls, and efficient workflows.
7. **Human control** — administrators retain control over enabled capabilities; sensitive operations require appropriate verification and confirmation.
8. **Channel-aware experiences** — preserve shared business logic while adapting presentation to each communication channel.
9. **Consistent visual language** — use reusable components, restrained visual hierarchy, and accessible feedback.
10. **Privacy by design** — isolate organization data, minimize personal information collection, and enforce least-privilege access.

## Accessibility & Inclusion

Target WCAG 2.2 AA across web interfaces. Support English and Spanish through internationalization, with light and dark themes treated as first-class experiences. Provide keyboard navigation, visible focus, accessible labels, sufficient contrast, responsive layouts, and reduced-motion support. Interactive chat components must provide accessible alternatives where necessary.

## MVP Scope

- Organization registration, authentication, and role-based access.
- One configurable intelligent assistant per organization.
- Public web chat and embeddable widget.
- Conversations, contacts, anonymous sessions, and identity verification for protected operations.
- Miniapp catalog and activation management.
- Appointments miniapp: services, professionals, availability, booking, rescheduling, and cancellation.
- Basic business knowledge and FAQ management.
- Predefined interactive chat components.
- Basic usage tracking and internal platform administration.

The products miniapp is a proposed next increment, subject to customer validation.

## Business Model

Proposed recurring subscriptions per organization, differentiated by enabled capabilities, usage allowances, and supported channels. AI consumption and external integration costs must be accounted for. Pricing and plan limits remain subject to commercial validation.

## Non-goals for the MVP

- Multiple independent assistants per organization.
- Workspaces within organizations.
- WhatsApp or other external messaging integrations.
- Third-party executable miniapps or arbitrary AI-generated frontend code.
- A complete ERP, advanced CRM, or accounting system.
- A custom internal React administration dashboard before it is operationally justified.

## Success Metrics

- Organizations that activate and publish an assistant.
- Time from registration to first useful customer interaction.
- Successful customer task completion and booking conversion.
- Reduction in repetitive manual interactions.
- Tool execution success and error rates.
- Customer and organization satisfaction.
- Paid conversion, retention, monthly recurring revenue, and AI cost per organization.

## Product Vision

Evolve from a web-based intelligent assistant with modular business tools into an omnichannel SaaS platform for customer engagement and business automation. Expand capabilities based on demonstrated customer needs while preserving simplicity, security, and organization-level control.
