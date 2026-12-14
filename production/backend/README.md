# PostgreSQL foundation for official VK promotion

First **production-targeted** increment, not a released service. It implements
authenticated-context persistence for creating and reading requests for community
posts. No HTTP endpoints or staging demo headers are reused. The caller must
supply `TrustedContext.actor_id` from an authenticated server session; a
workspace ID selects scope but never grants access. The database checks active
membership and applies row-level security using transaction-local settings.

## Included

- Versioned transactional SQL, role grants, membership RLS, a workspace-scoped
  open-request constraint, append-only initial event and workspace+actor-scoped
  idempotency receipts. The event, request and receipt commit together.
- Creates only `awaiting_payment`; no mutation endpoint, charge, real campaign,
  worker, ad platform access or database fallback.
- `create(scope, key, object_url, budget_minor, starts_at=..., ends_at=..., authority_confirmed=True, comment=None)` and `get(scope, request_id)`.
  Same key and normalized body replay the immutable initial response. A changed
  body or separate request for an already active community post returns 409.
- A single owner is enforced *at most*; the future workspace-provisioning
  service must ensure there is always an owner and preserve this invariant on
  transfer. Workspace and membership management are not available to the
  request runtime role in this increment.

## Local verification

From this directory, using Python 3.12:

```bash
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
VK_PROMO_RUN_POSTGRES_TESTS=1 python -m unittest discover -s tests -v
```

The opt-in integration suite starts a disposable cluster on loopback with
random passwords, applies the SQL to that cluster, runs as a separate limited
login, and shuts the database down. It never uses `VK_PROMO_DATABASE_URL`.
Use a current PostgreSQL release on staging and rerun there before release.

## Deployment prerequisites for the future release

Apply migrations with a separate migration identity authorized to provision
roles; do not use that identity at runtime. Migration 0001 assumes a fresh
dedicated cluster without a pre-existing `vk_promo_runtime` cluster role.
Provision a restricted application login inheriting the `vk_promo_runtime`
role and use an explicit `VK_PROMO_DATABASE_URL` (with verified TLS for remote
production). Never give the application login the owner, superuser or
BYPASSRLS role. It is not a connection available to end users: direct possession
of its credentials could allow tampering with scoped settings, so credentials
must be held only by the backend. The library rejects privileged DSNs.

Next gate: verified authentication and workspace membership management,
documented OpenAPI with integration coverage, production-sized load tests,
review of migration ownership and connections, funded-request transaction
and ledger/audit design. No payment, provider or advertising activation
until design approval and authorized test-mode integrations.

Migration 0002 adds required UTC-Z period and authority attestation for new
requests. The existing creator ID and creation instant are first-version attestation evidence. Existing
unknown values stay NULL and old receipts remain unmodified; callers attempting
to replay a legacy create key get 409, not an unsafe second create or a guessed
payload. A calendar date selection is converted from Europe/Moscow at the
client boundary; the database persists exact UTC instants.
