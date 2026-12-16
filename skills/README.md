# Repository skills

These skills are project guidance for agents and contributors. They complement, but do not replace,
`AGENTS.md`, `GIT_POLICY.md`, `PRODUCT.md`, `DESIGN.md`, or the canonical ODD guide.

## Daily development baseline

Use these skills for the following work:

| Skill | Use when |
|---|---|
| [`odd-workflow`](odd-workflow/SKILL.md) | Planning, implementing, resuming, or closing feature work. |
| [`shadcn`](shadcn/SKILL.md) | Adding, composing, styling, or reviewing shadcn/ui components and registries. |
| [`vercel-composition-patterns`](vercel-composition-patterns/SKILL.md) | Designing reusable React APIs, compound components, providers, or flexible component composition. |
| [`vercel-react-best-practices`](vercel-react-best-practices/SKILL.md) | Writing, reviewing, or optimizing React code, data fetching, rendering, and bundle behavior. |

## Review and specialized skills

| Skill | Use when |
|---|---|
| [`web-design-guidelines`](web-design-guidelines/SKILL.md) | Auditing accessibility, responsive behavior, interaction states, or general web UI quality. |
| [`impeccable`](impeccable/SKILL.md) | Explicitly polishing, redesigning, auditing, or substantially improving a frontend surface. |
| [`caveman-commit`](caveman-commit/SKILL.md) | Creating a Conventional Commit message when requested. |
| [`find-skills`](find-skills/SKILL.md) | Searching for an additional installable skill. |

`design-taste-frontend` is not part of the default dashboard workflow because it targets landing
pages, portfolios, and redesigns rather than product dashboards and data-heavy interfaces.

## Application order

For a normal frontend feature, apply the skills in this order:

1. `odd-workflow` for scope, planning, task tracking, and verification.
2. `shadcn` for existing UI components and component registries.
3. `vercel-composition-patterns` for reusable component API design.
4. `vercel-react-best-practices` for implementation and performance review.
5. `web-design-guidelines` or `impeccable` when the request includes a UI audit or visual polish.

The repository design system in [`../DESIGN.md`](../DESIGN.md) and the product architecture take
precedence over generic aesthetic advice. Do not apply a skill mechanically when it conflicts with
an explicit product, security, accessibility, or architecture requirement.

## External UI and motion skills

The following skills are installed under `.agents/skills/` and are part of the project's frontend
quality workflow:

| Skill | Use when |
|---|---|
| `emil-design-eng` | Polishing components, hover/focus states, transitions, and interaction details. |
| `animate` | Creating new web animations. |
| `animation-performance` | Investigating slow, choppy, or expensive animations. |
| `review-animations` | Auditing existing animation and motion code. |
| `improve-animations` | Reviewing the whole codebase and producing a prioritized motion-improvement plan. |
| `break-ui` | Testing components with extreme data and difficult UI states. |
| `fix-layout-shift` | Finding and fixing layout shifts caused by loading, fonts, images, or dynamic content. |
| `learn-taste` | Converting design corrections into durable rules in `DESIGN.md`. |

Use these skills selectively according to their descriptions. `DESIGN.md`, accessibility, product
requirements, and performance constraints remain authoritative.
