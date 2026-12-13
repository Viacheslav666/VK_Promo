# HTTP contract: promotion requests

Design for the authenticated increment. The persistence layer and form in this commit are not an implementation of this HTTP contract.

## Identity and access

Use a same-origin Secure, HttpOnly, SameSite=Lax session cookie. Resolve actor and current workspace membership on the server for every request. Workspace IDs are selectors, never proof of access. Owner and manager may create; viewers may only read. Creation requires verified email, a server-issued CSRF token in X-CSRF-Token and a trusted Origin. Return Cache-Control: no-store. Never accept role or actor headers from the client.

## Routes

- POST /v1/requests: workspace_id (UUID), format ("post"), object_url (canonical community post URL), budget_minor (integer kopecks, initially 10,000–10,000,000 inclusive; deployment limits must be validated), currency ("RUB"), period ({starts_at, ends_at} as UTC RFC3339, start before end), authority_confirmed (true), optional comment (up to 500 characters). Require Idempotency-Key (16–128 ASCII letters, digits, dot, underscore, colon or hyphen) scoped to workspace and actor. Return 201 with Location and the original response on identical retry. Initial state is awaiting_payment, version 1. No operation spends money.
- GET /v1/requests?workspace_id=&status=&limit=&cursor=: return items and next_cursor. Cursor binds workspace and filter; sort by created_at and id.
- GET /v1/requests/{id}?workspace_id=: return request detail after membership check. Allowlist response fields; do not expose operator-only notes or advertiser identifiers.

Response fields: id, workspace_id, format, canonical_post_id, budget_minor, currency, period, status, version, created_at. Collect and verify advertising registration information before approval; this endpoint does not register or start ads.

## Errors

Use an envelope with error.code, error.message, error.request_id and error.field (null if not relevant).

| HTTP | Codes |
|---|---|
| 401 | authentication_required |
| 403 | email_unverified, csrf_invalid, workspace_write_forbidden |
| 404 | workspace_not_found, request_not_found (including cross-tenant access) |
| 409 | idempotency_conflict, active_duplicate |
| 422 | invalid_idempotency_key, invalid_object_url, invalid_budget, invalid_currency, invalid_period, authority_confirmation_required, unsupported_format, invalid_body, invalid_cursor |
| 429 | rate_limited, with Retry-After |

Before wiring the frontend: freeze the exact OpenAPI and fixtures; align database fields, field normalization and limit settings with it. Require tests against a real test PostgreSQL instance and application-level access checks.
