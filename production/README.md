# Production track

This is the start of the production implementation for an official VK Ads promotion request portal. It is not a deployable service yet.

- backend: PostgreSQL migration, tenant-scoped persistence, idempotent creation and read, and tests. The repository receives authenticated context from an application layer that is not yet connected.
- frontend: local form foundation and a guarded, unwired same-origin transport. The form does not send requests, accept payment or start campaigns.
- contracts: draft for the first authenticated HTTP increment.
- tests: QA acceptance matrix. Passing core tests does not establish integration or release readiness.

Next gate: server-side session and membership verification, role and CSRF enforcement, stable request schemas and a browser-to-PostgreSQL test. Real provider credentials, payments, advertising and production deploy are not part of this increment.
