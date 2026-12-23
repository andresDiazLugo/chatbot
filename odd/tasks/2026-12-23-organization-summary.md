# Organization Summary Implementation Plan

**Goal:** Maquetar la sección `Resumen` del dashboard con datos hardcodeados y componentes compartidos.

**Status:** Planning captured after provisional implementation; tasks below remain the authoritative execution checklist.

**Spec:** [docs/superpowers/specs/2026-12-23-organization-summary-design.md](../../docs/superpowers/specs/2026-12-23-organization-summary-design.md)

## Global Constraints

- Follow FSD boundaries and reuse `frontend/shared/ui` components.
- Keep mock data separate from the page view.
- Do not add backend behavior or contracts for this mock-only feature.

## Review Focus

1. Route and navigation behavior.
2. Responsive/accessibility quality.
3. ESLint, TypeScript, and diff checks.

---

### Task 1: Register route and navigation

- [x] **Step 1: Add `/summary` route and enable the sidebar item.**
- [x] **Step 2: Verify active-state behavior.**

### Task 2: Implement the summary screen

- [x] **Step 1: Isolate hardcoded metrics and activity data.**
- [x] **Step 2: Compose the screen using shared shadcn cards.**
- [x] **Step 3: Review responsive and accessible states.**

### Task 3: Verify

- [x] **Step 1: Run ESLint, TypeScript build, and `git diff --check`.**
- [x] **Step 2: Update this task file with observed results.**

## Log

- L1: "bueno haz todo eso si necesitas componentes de metricas usemos la de shadcn cada componentes que necesites busca en shadcn y colocala en la carpeta share"
- L2: "veo que no estas siguiendo la estructura del proyecto, revisa antes de implementar ya que debes crear el planeamiento, despues las tareas"
- L3: Existing summary implementation is provisional and requires task-by-task reconciliation.
- L4: Implementation reconciled and verified with ESLint, TypeScript build, and `git diff --check`.
