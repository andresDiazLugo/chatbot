# Organization Dashboard

React 19 organization dashboard for MicroHub-bot. The application follows Feature-Sliced Design.
Forms use React Hook Form.

Visual implementation follows the repository's [DESIGN.md](../DESIGN.md). Read it before adding or
changing dashboard components, layouts, colors, typography, spacing, responsive behavior, or
interaction states.

The design tokens are declared in `src/index.css` using Tailwind CSS v4's `@theme` directive. Use
the generated utilities such as `bg-brand-purple`, `font-display`, `text-heading-1-lg`,
`rounded-standard`, `shadow-elevation-2`, and the named responsive breakpoints instead of repeating
raw design values in components. The custom display fonts are declared with fallbacks and require
their font files to be added before they can render as the primary typeface.

## Feature-Sliced Design structure

The source tree is organized by responsibility rather than by technical type:

```text
src/
├── app/              # Application assembly: global providers and route composition.
│   ├── providers/    # Root providers, such as the TanStack Query client.
│   └── router/       # Browser routes and route-level composition.
├── pages/            # Complete screens selected by the router.
│   ├── products/     # Product list screen.
│   ├── product-create/ # Product creation screen.
│   ├── product-detail/ # Product detail screen.
│   ├── product-edit/   # Product editing screen.
│   └── not-found/    # Fallback screen for unknown routes.
├── widgets/          # Large reusable UI blocks composed from entities and features.
│   └── product-table/ # Product list/table composition.
├── features/         # User actions with a clear business purpose.
│   ├── create-product/ # Form, validation schema, and create mutation.
│   ├── edit-product/   # Product editing interaction.
│   └── delete-product/ # Product deletion interaction and confirmation.
├── entities/         # Domain concepts and their reusable data/UI pieces.
│   └── product/
│       ├── api/      # Product HTTP functions.
│       ├── model/    # Product types, query keys, and TanStack Query hooks.
│       └── ui/       # Product presentation components.
├── shared/           # Reusable code without product-specific business meaning.
│   ├── api/          # Axios instance and transport configuration.
│   ├── config/       # Shared route and runtime configuration.
│   └── ui/           # shadcn/ui and other reusable visual primitives.
├── App.tsx           # Root application component; currently mounts the router.
├── main.tsx          # React entry point; mounts global providers and App.
└── index.css         # Global CSS and Tailwind entry point.
```

### Import responsibilities

- `app` may compose all lower layers but should not contain domain business rules.
- `pages` compose widgets, features, entities, and shared UI for a route.
- `widgets` compose substantial interface sections; they should not own unrelated pages.
- `features` implement user intentions such as create, edit, and delete.
- `entities` expose reusable domain data, queries, and UI through their public `index.ts`.
- `shared` remains business-agnostic and must not import from product-specific slices.
- Server state belongs to TanStack Query; Zustand is reserved for client-only global state.
- Forms belong to features and use React Hook Form for field state, validation integration, and
  submission state.

The product folders that are not implemented yet remain placeholders until their vertical slice is
authorized and built.

The `/components` route is the living catalog for `shared/ui`. It currently demonstrates the
shadcn-style `Input`, `Button`, `Card`, and `Textarea` components. Inputs support `default`,
`filled`, and `ghost` variants; `sm`, `md`, and `lg` sizes; labels, hints, and accessible error
messages. Buttons expose primary, secondary, outline, ghost, and danger variants.
Toast notifications expose `default`, `success`, `warning`, and `error` variants and are mounted
globally through `ToastProvider` in `main.tsx`.
`LoaderGrid` is available for loading states with `sm`, `md`, and `lg` sizes, accessible status
text, and reduced-motion support.

## Development

Run these commands from `dashboard-app/`:

```bash
pnpm install
pnpm dev
pnpm lint
pnpm build
```

This app uses `pnpm` exclusively. The committed lockfile is `pnpm-lock.yaml`.
