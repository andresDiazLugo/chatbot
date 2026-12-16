# Shared Input Components Implementation Plan

> **For agentic workers:** Read the frontend architecture and design system before any task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a reusable shadcn-style Input component and a `/components` catalog route for shared UI components.

**Architecture:** The Input belongs to `shared/ui/input`; the catalog is a route-level page in `pages/components` and consumes the public `shared/ui` entry point.

**Tech Stack:** React 19, TypeScript, Tailwind CSS, React Router, and React Hook Form-compatible input props.

**Spec:** [Frontend architecture](../../docs/architecture/09-frontend.md) and [DESIGN.md](../../DESIGN.md).

## Global Constraints

- The Input must support accessible labels, hints, errors, disabled state, variants, and sizes.
- Shared UI must remain business-agnostic.
- The `/components` route is a living catalog, not a place for product business logic.

## Tasks

- [x] **Task 1: Create the shared Input** — Added variants, sizes, error messaging, and ARIA relationships.
- [x] **Task 2: Add the components catalog route** — Added `/components` and Input demonstrations.
- [x] **Task 3: Verify** — `pnpm build`, `pnpm lint`, and `git diff --check` passed.

## Log

- L1: "podemos crear comopenete input de shadcn en shared creemos varios tipos que puedan recibir errores, estilos que tengan varias alternativas una vez creadas creemos una ruta llamada components donde vamos a poder ver todos los componeentees que tenemos en shared"
