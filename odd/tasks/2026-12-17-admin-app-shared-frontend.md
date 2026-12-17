# Admin App and Shared Frontend Foundation Implementation Plan

> **For agentic workers:** Read the linked repository instructions before changing either frontend.

**Goal:** Create `frontend/admin-app/` with the same Vite/React/FSD structure as `frontend/dashboard-app/` and make the frontend shared code available to both applications.

**Architecture:** Two independent Vite applications with product-specific `src/app`, `pages`, `widgets`, `features`, and `entities` slices. Shared UI, API, configuration, and utilities live in `frontend/shared/` and are resolved through the `@shared` alias.

**Tech Stack:** React 19, TypeScript, Vite, Tailwind CSS, React Router, Zustand, TanStack Query, Axios, React Hook Form, and pnpm.

## Global Constraints

- Keep shared code free of product-specific imports.
- Preserve the existing dashboard structure and behavior.
- Do not add authorization decisions or secrets to either frontend.
- Verify both applications independently.

## Review Focus

1. Both apps resolve the same root `shared/` source.
2. TypeScript and Vite aliases agree in both applications.
3. `admin-app/` does not retain a duplicate `src/shared/` implementation.

---

### Task 1: Create the admin application structure

- [x] Copy the dashboard application foundation and FSD source structure into `admin-app/`.
- [x] Set the admin package name and document title.

### Task 2: Extract and configure shared frontend code

- [x] Move `dashboard-app/src/shared/` to the repository-root `shared/` directory.
- [x] Configure `@shared` in both TypeScript and Vite configurations.
- [x] Update product and shared imports to use `@shared`.

### Task 3: Verify both applications

- [ ] Run install, typecheck/build, lint, and diff checks for both applications.

## Log

- L1: "tengo una feature nueva ahora debemos crear el admin-app del frontend  y quiero que este directorio C:\\Users\\andre\\Desktop\\proyectos\\MicroHub-bot\\dashboard-app\\src\\shared sea compartido por los dos frontends y la estructura del admin-app sea la misma que dashboard-app puedes copiarla"
- L2: `frontend/shared/` selected as the common source, with `@shared` aliases in both apps.
- L3: Both applications and the shared frontend code were grouped under `frontend/`.
