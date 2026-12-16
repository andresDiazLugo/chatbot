# Organic Driven Development (ODD)

ODD is MicroHub-bot's development workflow. It starts from the authorized outcome and existing code, adding only the planning, delegation, and verification that the work requires. It does not replace requirements, tests, human authorization, or the rules in [AGENTS.md](../AGENTS.md) and [GIT_POLICY.md](../GIT_POLICY.md).

## Workflow

1. **Authorize.** Establish the requested outcome, scope, and non-goals. Investigation, explanation, review, and planning requests are read-only with respect to implementation. If change intent is ambiguous, ask one focused question and wait.
2. **Explore.** Read [AGENTS.md](../AGENTS.md), [GIT_POLICY.md](../GIT_POLICY.md), the relevant area README, and applicable documentation in [`docs/`](../docs/): architecture, ADRs, roadmap, existing plans, and specifications. For frontend UI work, also read [`DESIGN.md`](../DESIGN.md). Review the existing code as well. Do not infer current behavior from old checkboxes alone.
   Apply the relevant repository skills from [`skills/README.md`](../skills/README.md): use `shadcn` for shadcn/ui work, React composition patterns for reusable component APIs, and React best practices for implementation and performance review.
3. **Resolve uncertainty.** Ask only about product or architectural decisions that could materially change the result. Decisions marked OPEN in the ADRs must not be made permanent silently; they require an ADR.
4. **Classify.** Small, understood work with contained risk may be implemented inline without a mandatory tracking file. Large work needs durable tracking. High-risk work requires risk assessment and independent verification.
5. **Track when needed.** Before implementing large work, create or reconcile the plan and specification in `docs/superpowers/plans/<YYYY-MM-DD>-<feature-name>.md` and `docs/superpowers/specs/<YYYY-MM-DD>-<feature-name>-design.md`, when both are needed. The corresponding task file belongs in `odd/tasks/<feature-name>.md` and must preserve the plan's operational structure: context, goal, architecture, stack, constraints, review focus, and detailed tasks with `- [ ]` checkboxes.
6. **Implement and verify incrementally.** Work in reviewable units within the authorized scope. Mark a task in progress before starting it and complete it only after observing the outcome and running the applicable checks. Do not ask for permission at every task boundary.
7. **Close.** Review the diff against the request and applicable standards. Report the outcome, verification commands and results, skipped or failed checks, risks, assumptions, and pending decisions. Never report unverified work as complete.

## Tracking structure

Plans and task files use English technical content and preserve the user's exact requirements in their original language. The plan is the structural model for the task file, following the style of `docs/superpowers/plans/2026-12-15-own-authentication.md`.

Whenever a plan or specification is created, every executable unit must become a checkbox task. The AI must mark `- [x]` only after completing the task and observing its result, including the applicable check. Work in progress may be written as `- [ ] **IN PROGRESS**`; tasks must not be marked complete in advance.

The task file must begin with this structure and expand it with the plan's specific details:

```markdown
# <Feature name> Implementation Plan

> **For agentic workers:** Read the linked specification in full before any task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** <Authorized objective.>

**Architecture:** <Affected modules and boundaries.>

**Tech Stack:** <Relevant technologies and dependencies.>

**Spec:** [docs/superpowers/specs/<spec>.md](../../docs/superpowers/specs/<spec>.md)

## Global Constraints

- <Constraint that applies to every task.>

## Review Focus

1. <High-risk behavior or invariant to verify.>

---

### Task 1: <Task name>

**Files:**
- Modify: `<path>`
- Test: `<path>`

- [ ] **Step 1: Write the failing tests**
- [ ] **Step 2: Run them to see them fail**
- [ ] **Step 3: Implement the change**
- [ ] **Step 4: Run the relevant checks**

### Task 2: <Task name>

- [ ] **Step 1: <Action>**

## Log

- L1: "<Original user request, verbatim>"
- L2: <Later user correction, decision, verification evidence, or blocker>
```

Plans and specifications are created inside `docs/`; executable task tracking lives in `odd/`. Requirement changes are appended verbatim to the log. Update only affected specifications and reopen only affected tasks. Record actual commits and checks; never invent them. Do not commit unless the user asks and [GIT_POLICY.md](../GIT_POLICY.md) is followed.

## Delegation and verification

- The primary agent remains responsible for scope, routing, test importance, findings, and delivery.
- Use subagents only for bounded work that genuinely benefits from delegation. Their edit surfaces must be restricted; parallel writers require disjoint surfaces.
- Decide test importance before delegation using `AGENTS.md`. High-importance behavior changes use test-first development when possible: RED, GREEN, then refactor.
- Changes affecting authorization, cross-workspace isolation, secrets, data integrity, shared contracts, concurrency, or regressions without effective tests require independent verification.
- Run the most specific applicable checks and `git diff --check`. Native review is separate from functional verification.

## Commands

| Command | Purpose |
|---|---|
| `/odd-plan <scope>` | Explore and plan; create tracking only when needed. |
| `/odd-apply <scope-or-task-file>` | Implement the authorized scope and verify it. |
| `/odd-close <scope-or-task-file>` | Review evidence and report completion or concrete blockers. |

Planning does not authorize implementation. Closing does not authorize publishing, marking unfinished work complete, or deleting historical artifacts.

## Existing artifacts

ADRs, architecture documents, the roadmap, plans, and existing specifications remain intact as context and sources of requirements. Before resuming a feature, reconcile its requirements and evidence with the current code and request. New work follows ODD and may link previous artifacts from its task file.
