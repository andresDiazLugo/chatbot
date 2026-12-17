# Frontend applications

## Frontend applications

### Flutter user application

The user-facing application is planned in Flutter, targeting Web/PWA first and native Android/iOS later.

It should provide access to:

- Workspace selection and creation.
- Conversation interface.
- Micro-app experiences.
- Notifications and handoff status.
- Account and membership settings.

Use the same backend API and domain contracts as the React dashboard.

Do not duplicate business logic in Flutter. The backend remains authoritative.

Flutter Web trade-offs should be considered for SEO, accessibility, browser integration, initial load, and platform-specific behavior. Marketing/landing pages may be separate from the authenticated application.

### React organization dashboard

The organization dashboard lives in `dashboard-app/` and is built with React 19, Vite, and
Feature-Sliced Design. It uses Tailwind CSS and shadcn/ui for styling and components, React Router
for routing, Zustand for client state, and TanStack Query with Axios for server requests.
Forms use React Hook Form for registration, validation orchestration, submission state, and field
state management.

Frontend visual decisions follow the shared [design system](../../DESIGN.md), including colors,
typography, spacing, responsive behavior, accessibility, interaction states, and component styling.
When the design system conflicts with an accessibility or backend-security requirement, the latter
takes precedence and the design decision must be documented.

Frontend implementation follows the repository skills in [`skills/README.md`](../../skills/README.md):
shadcn for UI components, React composition patterns for reusable APIs, and React best practices for
performance. Use the web design guidelines or Impeccable only when the task includes a UI review,
audit, redesign, or visual polish request.
Impeccable must read the existing `DESIGN.md` and frontend tokens before proposing visual changes;
the repository design system remains authoritative.

Motion and frontend quality work may use the selected external skills documented in
[`skills/README.md`](../../skills/README.md): `emil-design-eng`, `animate`,
`animation-performance`, `review-animations`, `improve-animations`, `break-ui`,
`fix-layout-shift`, and `learn-taste`.

It should provide:

- Workspace administration.
- Members and roles.
- Assistant and micro-app configuration.
- Connection groups and tools.
- Secret configuration (write/replace/mask only).
- Human handoff management.
- Execution Inspector.
- Metrics and audit views.

The React dashboard must not bypass backend authorization. Hiding a button is not permission enforcement.

The platform administration dashboard is a separate future application in `admin-app/`.

#### Organization dashboard structure

`dashboard-app/src/` follows Feature-Sliced Design. The full file tree is maintained in the
dashboard README; the architectural responsibilities are:

- `app/`: application assembly, global providers, and route composition.
- `pages/`: complete route-level screens.
- `widgets/`: large reusable UI sections composed from lower slices.
- `features/`: user intentions such as create, edit, and delete product.
- `entities/`: reusable domain types, API functions, query keys, hooks, and UI components.
- `shared/`: business-agnostic API, configuration, utilities, and shadcn/ui components.
- `App.tsx`: root component that mounts the router.
- `main.tsx`: entry point that mounts global providers and `App`.

Slices expose public APIs through their `index.ts` files. `shared` must remain business-agnostic,
and higher-level slices may compose lower-level slices without moving business rules into the
frontend. Server state belongs to TanStack Query; Zustand is reserved for client-only global state.
Forms belong to features and use React Hook Form.

The `/components` route is the living catalog for reusable components in `shared/ui`. Shared
components should document and demonstrate their supported variants, sizes, states, and accessible
error behavior there. The initial catalog includes `Input`, `Button`, `Card`, `Textarea`, `Label`,
and `Toast`. Toast notifications are mounted globally and support `default`, `success`, `warning`,
and `error` feedback states. `LoaderGrid` provides a reusable loading state with accessible status
text and reduced-motion support.

### API contracts

Use OpenAPI as the contract between backend and clients. The backend generates it, with the JSON Schema of the streamed events, into [`contracts/`](../../contracts/README.md) ([ADR-0013](../decisions/0013-generated-api-contracts.md)); clients generate their types from those files and never write request or response types by hand.

Prefer generated clients or a documented contract-validation process for Dart and TypeScript. Avoid independently maintained request/response definitions drifting over time.

