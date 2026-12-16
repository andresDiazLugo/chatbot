# Organization Dashboard Foundation Implementation Plan

> **For agentic workers:** Read the linked specification in full before any task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create the initial organization dashboard frontend in `dashboard-app/` using React 19 and Feature-Sliced Design.

**Architecture:** A Vite React application with `app`, `pages`, `widgets`, `features`, `entities`, and `shared` slices. The platform admin dashboard remains reserved for `admin-app/`.

**Tech Stack:** React 19, TypeScript, Vite, Tailwind CSS, shadcn/ui, React Router, Zustand, TanStack Query, Axios, and React Hook Form.

**Spec:** [Organization dashboard frontend structure](../specs/2026-12-16-organization-dashboard-foundation-design.md)

## Global Constraints

- The dashboard must not bypass backend authorization or workspace isolation.
- Business rules remain in the FastAPI backend; frontend code consumes typed API contracts.
- Cross-layer imports must follow the FSD boundaries and public slice entry points.
- Use checkboxes as the source of task progress. Mark a step `[x]` only after verification.

## Review Focus

1. FSD boundaries and import direction.
2. Query and Axios configuration, including credentials and error handling.
3. Route fallback and provider composition.
4. No secrets or authorization decisions in the frontend bundle.

---

### Task 1: Create the Vite application foundation

**Files:**
- Create: `dashboard-app/`

- [ ] **Step 1: Create the Vite React TypeScript package**
- [ ] **Step 2: Configure Tailwind CSS and shadcn/ui conventions**
- [ ] **Step 3: Add Axios, TanStack Query, Zustand, and React Router**
- [ ] **Step 4: Run the frontend typecheck and build**

### Task 2: Create the FSD source structure

**Files:**
- Create: `dashboard-app/src/app/`, `pages/`, `widgets/`, `features/`, `entities/`, and `shared/`

- [ ] **Step 1: Add provider and router entry points**
- [ ] **Step 2: Add product entity, feature, widget, and page placeholders**
- [ ] **Step 3: Add public index files and route configuration**
- [ ] **Step 4: Run lint, typecheck, and build**

## Log

- L1: "vamos a crear el frontend con react 19, tailwind para los estilos, shadcn para usar componentes, react router para el manejo de rutas, zustand para manejos de estados globales, tanstak query para gestionar las request http, axios para las request, vite... primero nos enfoquemos en la app dashboard para las organizaciones"
- L2: "si" — confirmed `dashboard-app/` for the organization dashboard and reserved `admin-app/` for Platform Admin.
