# Organization Summary Implementation Plan

> **For agentic workers:** Read the linked specification in full before any task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Maquetar la sección `Resumen` del dashboard con datos hardcodeados, reutilizando componentes compartidos de shadcn.

**Architecture:** Route-level screen in `dashboard-app/src/pages/summary`, mock presentation data owned by the page slice, shared `Card` component consumed from `frontend/shared/ui`, and route/navigation registration in the app and organization layout.

**Tech Stack:** React 19, TypeScript, React Router, Tailwind CSS, shared shadcn/ui components, and `react-icons` already present in the repository.

**Spec:** [2026-12-23-organization-summary-design.md](../specs/2026-12-23-organization-summary-design.md)

## Global Constraints

- Keep mock data isolated and do not invent backend contracts.
- Follow FSD public entry points and keep `shared` business-agnostic.
- Reuse existing shared UI before creating new components.
- Preserve the existing organization layout and tenant-safe frontend boundaries.

## Review Focus

1. Route and sidebar active-state correctness.
2. Responsive composition and accessibility of interactive elements.
3. Replacement path from mock data to generated backend contracts.
4. ESLint, TypeScript, and diff cleanliness.

---

### Task 1: Register the summary route and navigation

**Files:**
- Modify: `frontend/shared/config/routes.ts`
- Modify: `frontend/dashboard-app/src/app/router/router.tsx`
- Modify: `frontend/dashboard-app/src/widgets/organization-layout/ui/OrganizationLayout.tsx`

- [x] **Step 1: Add the `/summary` route constant and route element.**
- [x] **Step 2: Enable `Resumen` and derive its active state from the current path.**
- [x] **Step 3: Run route-focused TypeScript and lint checks.**

### Task 2: Build the summary page with isolated mock data

**Files:**
- Create: `frontend/dashboard-app/src/pages/summary/index.ts`
- Create: `frontend/dashboard-app/src/pages/summary/model/summaryData.ts`
- Create: `frontend/dashboard-app/src/pages/summary/ui/SummaryPage.tsx`

- [x] **Step 1: Define typed mock metrics and recent activity data outside the view.**
- [x] **Step 2: Compose the page from the existing shared `Card` components.**
- [x] **Step 3: Add responsive layout, accessible labels, focus states, and mock actions.**
- [x] **Step 4: Review the page against `DESIGN.md` and frontend architecture.**

### Task 3: Verify and close

- [x] **Step 1: Run ESLint.**
- [x] **Step 2: Run the TypeScript build.**
- [x] **Step 3: Run `git diff --check` and review the final diff.**
- [x] **Step 4: Record actual verification evidence and any remaining limitation.**

## Log

- L1: "bueno haz todo eso si necesitas componentes de metricas usemos la de shadcn cada componentes que necesites busca en shadcn y colocala en la carpeta share"
- L2: "veo que no estas siguiendo la estructura del proyecto, revisa antes de implementar ya que debes crear el planeamiento, despues las tareas"
- L3: The initial implementation exists provisionally; it must be reconciled against this plan and its tasks before being reported as complete.
- L4: Reconciled the implementation with the plan. `eslint`, `tsc -b`, and `git diff --check` passed. The screen remains mock-only until backend contracts exist.
