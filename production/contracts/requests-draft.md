# HTTP contract: promotion requests

Design for the authenticated increment. The persistence layer and form in this commit are not an implementation of this HTTP contract.

## Identity and access

Use a same-origin Secure, HttpOnly, SameSite=Lax session cookie. Resolve actor and current workspace membership on the server for every request. Workspace IDs are selectors, never proof of access. Owner and manager may create; viewers may only read. Creation requires verified email, a server-issued CSRF token in X-CSRF-Token and a trusted Origin. Return Cache-Control: no-store. Never accept role or actor headers from the client.

## Routes

- POST /v1/requests: workspace_id (UUID), format ("post"), object_url (canonical community post URL), budget_minor (integer kopecks, initially 10,000–10,000,000 inclusive; deployment limits must be validated), currency ("RUB"), period ({starts_at, ends_at} as UTC RFC3339, start before end), authority_confirmed (true), optional comment (up to 500 characters). Require Idempotency-Key (16–128 ASCII letters, digits, dot, underscore, colon or hyphen) scoped to workspace and actor. Return 201 with Location and the original response on identical retry. Initial state is awaiting_payment, version 1. No operation spends money.
- GET /v1/requests?workspace_id=&status=&limit=&cursor=: return items and next_cursor. Cursor binds workspace and filter; sort by created_at and id.
- GET /v1/requests/{id}?workspace_id=: return request detail after membership check. Allowlist response fields; do not expose operator-only notes or advertiser identifiers.

Response fields: id, workspace_id, format, canonical_post_id, budget_minor, currency, period, authority_confirmed, comment, status, version, created_at. Use this allowlist for the creation receipt and detail; this slice uses the same representation for list items. Do not include advertiser identifiers or operator-only notes. Collect and verify advertising registration information before approval; this endpoint does not register or start ads.

## Normalization, storage and historical rows

- The calendar uses Europe/Moscow. Both dates selected in the form are inclusive: convert midnight of the first date and midnight after the last date in Moscow to UTC. The interval is [starts_at, ends_at); a single calendar day is valid.
- Wire timestamps require Z, hours, minutes, seconds, and at most six fractional digits; parse actual dates/times, reject invalid dates, offsets, leap seconds, and reversed/empty intervals. Normalize to UTC instants before comparing and fingerprinting; store as timestamptz.
- Accept only literal JSON true for authority_confirmed. Persist the original verified actor and server attestation time; this does not prove permissions in VK.
- For comment, omit or send null for no value. Normalize CRLF/CR to LF, strip only ASCII spaces, tabs and line breaks from edges, and normalize empty to null. Reject NUL, unpaired Unicode surrogates, or a normalized length over 500 Unicode code points; preserve interior and case. Store and render as plain text.
- Fingerprint the entire canonical request, including format, canonical post ID, budget and currency, period, authority and normalized comment. Authorize before replay. Changed payload with the same key yields 409 idempotency_conflict even if the request also matches an active duplicate. Identical retries return the original success without changing the original actor, time, or row. Legacy fingerprints that omitted any of these fields cannot prove equality: return 409 idempotency_conflict even for an apparently exact retry. Old rows remain readable; display unavailable period or authority as null, never infer them.

## Errors

Use an envelope with error.code, error.message, error.request_id and error.field (null if not relevant).

| HTTP | Codes |
|---|---|
| 401 | authentication_required |
| 403 | email_unverified, csrf_invalid, workspace_write_forbidden |
| 404 | workspace_not_found, request_not_found (including cross-tenant access) |
| 409 | idempotency_conflict, active_duplicate |
| 422 | invalid_idempotency_key, invalid_object_url, invalid_budget, invalid_currency, invalid_period, authority_confirmation_required, invalid_comment, unsupported_format, invalid_body, invalid_cursor |
| 429 | rate_limited, with Retry-After |

Before wiring the frontend: freeze the exact OpenAPI and fixtures; align database fields, field normalization and limit settings with it. Require tests against a real test PostgreSQL instance and application-level access checks.
