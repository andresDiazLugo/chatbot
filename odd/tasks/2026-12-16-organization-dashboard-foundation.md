# Organization Dashboard Foundation Implementation Plan

> **For agentic workers:** Read the linked specification in full before any task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create the initial organization dashboard frontend in `dashboard-app/` using React 19 and Feature-Sliced Design.

**Architecture:** Vite React application with `app`, `pages`, `widgets`, `features`, `entities`, and `shared` slices. The platform admin dashboard remains reserved for `admin-app/`.

**Tech Stack:** React 19, TypeScript, Vite, Tailwind CSS, shadcn/ui, React Router, Zustand, TanStack Query, Axios, and React Hook Form.

**Spec:** [docs/superpowers/specs/2026-12-16-organization-dashboard-foundation-design.md](../../docs/superpowers/specs/2026-12-16-organization-dashboard-foundation-design.md)

## Global Constraints

- The dashboard must not bypass backend authorization or workspace isolation.
- Business rules remain in the FastAPI backend; frontend code consumes typed API contracts.
- Cross-layer imports must follow FSD boundaries and public slice entry points.
- Mark a step `[x]` only after completing it and observing the applicable verification.

## Review Focus

1. FSD boundaries and import direction.
2. Query and Axios configuration, including credentials and error handling.
3. Route fallback and provider composition.
4. No secrets or authorization decisions in the frontend bundle.

---

### Task 1: Create the Vite application foundation

**Files:**
- Create: `dashboard-app/`

- [x] **Step 1: Create the Vite React TypeScript package** — package and source foundation created.
- [x] **Step 2: Configure Tailwind CSS and shadcn/ui conventions** — Tailwind Vite plugin and shared UI boundary configured; shadcn components remain to be added per feature.
- [x] **Step 3: Add Axios, TanStack Query, Zustand, and React Router** — dependencies and initial Axios/Query setup added.
- [x] **Step 4: Run the frontend typecheck and build** — `pnpm build` passed with elevated environment access.

### Task 2: Create the FSD source structure

**Files:**
- Create: `dashboard-app/src/app/`, `pages/`, `widgets/`, `features/`, `entities/`, and `shared/`

- [x] **Step 1: Add provider and router entry points** — Query provider, browser router, and not-found route added.
- [x] **Step 2: Add product entity, feature, widget, and page placeholders** — initial product vertical boundaries added.
- [x] **Step 3: Add public index files and route configuration** — public exports and root products route added.
- [x] **Step 4: Run lint, typecheck, and build** — `pnpm build` and `pnpm lint` passed.

## Log

- L1: "vamos a crear el frontend con react 19, tailwind para los estilos, shadcn para usar componentes, react router para el manejo de rutas, zustand para manejos de estados globales, tanstak query para gestionar las request http, axios para las request, vite... primero nos enfoquemos en la app dashboard para las organizaciones"
- L2: "si" — confirmed `dashboard-app/` for the organization dashboard and reserved `admin-app/` for Platform Admin.
- L3: `pnpm install` generated the local `pnpm-lock.yaml` and installed 227 packages. The initial sandbox build was blocked by environment access; the elevated build and lint passed.
- L4: The frontend package manager is `pnpm@12.4.2`; npm lockfiles and npm commands are not used.
- L5: React Hook Form is the standard form-management library for the organization dashboard.
