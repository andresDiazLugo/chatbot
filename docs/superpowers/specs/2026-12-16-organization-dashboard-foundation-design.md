# Organization Dashboard Frontend Foundation

## Scope

Create the first React frontend for organization owners, administrators, and staff. This scope is
limited to the application foundation and a product route placeholder; it does not implement
authentication, product CRUD, or the Platform Admin dashboard.

## Structure

The application lives in `dashboard-app/` and follows Feature-Sliced Design:

```text
src/
├── app/              # providers and router
├── pages/            # route-level compositions
├── widgets/          # substantial UI blocks
├── features/         # user actions and business interactions
├── entities/         # domain entities and their API/model/UI
└── shared/           # reusable API, config, and UI primitives
```

The initial product example includes `products`, `product-create`, `product-detail`,
`product-edit`, `not-found`, `product-table`, and product entity/features as placeholders for the
first vertical slice.

## Slice responsibilities

- `app/` assembles the application, global providers, and router.
- `pages/` contains complete route-level screens.
- `widgets/` contains large reusable UI sections such as the product table.
- `features/` contains user actions such as create, edit, and delete product.
- `entities/` contains reusable product types, API functions, query hooks, and presentation UI.
- `shared/` contains business-agnostic Axios, configuration, shadcn/ui, and utility code.
- `App.tsx` mounts the router; `main.tsx` mounts global providers and `App`.
- Product forms use React Hook Form. TanStack Query owns server state, while Zustand is reserved
  for client-only global state.

Each slice exposes only its public `index.ts` entry point when another slice needs to consume it.
Business rules and authorization remain in the FastAPI backend.

## Runtime boundaries

- `QueryProvider` owns TanStack Query configuration.
- `shared/api/axios.ts` owns the Axios instance and transport defaults.
- `app/router` owns route composition and the not-found route.
- Zustand stores are introduced only for client state that is not server state.
- TanStack Query owns request caching, loading, mutation, and invalidation state.
- API authorization remains enforced by the backend.
