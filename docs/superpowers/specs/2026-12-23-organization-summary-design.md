# Organization Summary Design

## Context

The organization dashboard has navigation and a layout, but the `Resumen` section does not yet have a route-level screen. Backend summary data is not available yet, so this feature is a presentational mock that must be easy to replace with typed API data later.

## Scope

- Add a responsive `/summary` page to the organization dashboard.
- Use hardcoded data only, isolated from the view.
- Reuse the shared shadcn `Card` component for metrics and content sections.
- Include summary metrics, assistant status, quick actions, and recent activity.
- Enable the `Resumen` item in organization navigation.

## Non-goals

- No backend requests, generated API contracts, authentication, authorization, or analytics calculations.
- No new dependency or bespoke shared component unless an existing shared component cannot cover the need.

## Layout

1. Page heading with assistant configuration CTA.
2. Four metric cards: conversations, contacts, products, and appointments.
3. Assistant status card and quick-actions card.
4. Recent activity card.

## Acceptance criteria

- The page is reachable at `/summary` and the sidebar marks `Resumen` active there.
- Mock data is defined outside the page component.
- Cards remain readable at mobile, tablet, and desktop widths.
- Interactive elements have accessible names and visible focus states.
- ESLint, TypeScript build, and `git diff --check` pass.
