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

### React administrative dashboard

The administrative dashboard is planned in React.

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

### API contracts

Use OpenAPI as the contract between backend and clients.

Prefer generated clients or a documented contract-validation process for Dart and TypeScript. Avoid independently maintained request/response definitions drifting over time.

