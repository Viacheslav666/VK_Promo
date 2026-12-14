"""Production-targeted persistence. Not a public API, and does not run campaigns."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
import re
from dataclasses import dataclass
from os import environ
from uuid import UUID, uuid4

_URL = re.compile(r"https://vk[.]com/(wall-[1-9][0-9]{0,18}_[1-9][0-9]{0,18})")
_UTC_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,6})?Z")
_KEY = re.compile(r"[A-Za-z0-9_.:-]{16,128}")


class RequestError(ValueError):
    def __init__(self, code: str, http_status: int) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status


@dataclass(frozen=True)
class TrustedContext:
    """Only build after server-side authentication. Workspace membership is checked in SQL."""
    actor_id: UUID
    workspace_id: UUID


@dataclass(frozen=True)
class Intake:
    canonical_post_id: str
    budget_minor: int

    starts_at: datetime
    ends_at: datetime
    authority_confirmed: bool
    comment: str | None

    @classmethod
    def validate(cls, object_url: str, budget_minor: int, starts_at: str, ends_at: str,
                 authority_confirmed: bool, comment: str | None = None) -> Intake:
        if not isinstance(object_url, str) or len(object_url) > 128 or not (post := _URL.fullmatch(object_url)):
            raise RequestError("invalid_object_url", 422)
        if type(budget_minor) is not int or not 10_000 <= budget_minor <= 10_000_000:
            raise RequestError("invalid_budget", 422)
        try:
            if not all(isinstance(t, str) and _UTC_TIME.fullmatch(t) for t in (starts_at, ends_at)):
                raise ValueError
            starts, ends = map(datetime.fromisoformat, (starts_at, ends_at))
            if starts >= ends:
                raise ValueError
        except ValueError as error:
            raise RequestError("invalid_period", 422) from error
        if authority_confirmed is not True:
            raise RequestError("authority_confirmation_required", 422)
        if comment is not None:
            if not isinstance(comment, str) or "\x00" in comment or any(0xD800 <= ord(c) <= 0xDFFF for c in comment):
                raise RequestError("invalid_comment", 422)
            comment = comment.replace("\r\n", "\n").replace("\r", "\n").strip(" \t\n") or None
            if comment is not None and len(comment) > 500:
                raise RequestError("invalid_comment", 422)
        return cls(post[1], budget_minor, starts, ends, True, comment)

    def fingerprint(self) -> str:
        # The schema prefix prevents legacy receipts from silently matching.
        normalized = [2, "post", "RUB", self.canonical_post_id, self.budget_minor, _utc(self.starts_at),
                      _utc(self.ends_at), self.authority_confirmed, self.comment]
        return hashlib.sha256(json.dumps(normalized, separators=(",", ":")).encode()).hexdigest()


def _utc(value: datetime) -> str:
    from datetime import UTC
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class RequestRepository:
    """Uses the non-owner runtime role; each method opens one explicit transaction."""

    def __init__(self, dsn: str) -> None:
        if not dsn.strip():
            raise ValueError("A dedicated PostgreSQL runtime DSN is required")
        self._dsn = dsn

    @classmethod
    def from_env(cls) -> RequestRepository:
        return cls(environ.get("VK_PROMO_DATABASE_URL", ""))

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self._dsn, row_factory=dict_row, connect_timeout=5)

    @staticmethod
    def _set_scope(conn, scope: TrustedContext) -> None:
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        from psycopg.rows import scalar_row

        with conn.cursor(row_factory=scalar_row) as cursor:
            role_is_safe = cursor.execute(
                "SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb) "
                "AND pg_has_role(current_user, 'vk_promo_runtime', 'USAGE') "
                "AND NOT pg_has_role(current_user, "
                "(SELECT nspowner FROM pg_namespace WHERE nspname='vk_promo'), 'USAGE') "
                "FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
        if role_is_safe is not True:
            raise RuntimeError("The runtime DSN must use a restricted, non-owner VK Promo PostgreSQL login")
        # set_config(..., true) is local to this transaction; a reused connection
        # must never retain a previous request's actor or workspace.
        conn.execute(
            "SELECT set_config('vk_promo.actor_id', %s, true), set_config('vk_promo.workspace_id', %s, true)",
            (str(scope.actor_id), str(scope.workspace_id)),
        )

    def create(self, scope: TrustedContext, key: str, object_url: str, budget_minor: int, *,
               starts_at: str, ends_at: str, authority_confirmed: bool, comment: str | None = None) -> dict:
        from psycopg.errors import InsufficientPrivilege, UniqueViolation
        from psycopg.types.json import Jsonb

        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise RequestError("invalid_idempotency_key", 422)
        data = Intake.validate(object_url, budget_minor, starts_at, ends_at, authority_confirmed, comment)
        fingerprint = data.fingerprint()
        lock_key = f"vk-promo:create:{scope.workspace_id}:{scope.actor_id}:{key}"
        try:
            with self._connect() as conn:
                self._set_scope(conn, scope)
                role = conn.execute(
                    "SELECT role FROM vk_promo.workspace_members WHERE workspace_id=%s AND user_id=%s",
                    (scope.workspace_id, scope.actor_id),
                ).fetchone()
                if not role or role["role"] not in {"owner", "manager"}:
                    raise RequestError("workspace_write_forbidden", 403)
                # Same key is serialized within its authenticated scope, not across tenants.
                # Hash collisions can cause extra waiting, but the unique key is checked in full.
                conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock_key,))
                receipt = conn.execute(
                    "SELECT request_hash, response FROM vk_promo.request_idempotency "
                    "WHERE workspace_id=%s AND actor_id=%s AND key=%s",
                    (scope.workspace_id, scope.actor_id, key),
                ).fetchone()
                if receipt:
                    if receipt["request_hash"] != fingerprint:
                        raise RequestError("idempotency_conflict", 409)
                    return receipt["response"]
                row = conn.execute(
                    "INSERT INTO vk_promo.promotion_requests"
                    "(id, workspace_id, created_by, canonical_post_id, budget_minor, starts_at, ends_at, authority_confirmed, comment) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "RETURNING id, workspace_id, canonical_post_id, budget_minor, currency, status, version, created_at, starts_at, ends_at, authority_confirmed, comment",
                    (uuid4(), scope.workspace_id, scope.actor_id, data.canonical_post_id, data.budget_minor, data.starts_at, data.ends_at,
                     data.authority_confirmed, data.comment),
                ).fetchone()
                result = _serialize(row)
                conn.execute(
                    "INSERT INTO vk_promo.request_idempotency"
                    "(workspace_id, actor_id, key, request_hash, request_id, response) VALUES (%s, %s, %s, %s, %s, %s)",
                    (scope.workspace_id, scope.actor_id, key, fingerprint, row["id"], Jsonb(result)),
                )
                return result
        except UniqueViolation as error:
            if error.diag.constraint_name == "one_open_request_per_workspace_post":
                raise RequestError("active_duplicate", 409) from error
            raise
        except InsufficientPrivilege as error:
            raise RequestError("workspace_write_forbidden", 403) from error

    def get(self, scope: TrustedContext, request_id: UUID) -> dict:
        with self._connect() as conn:
            self._set_scope(conn, scope)
            row = conn.execute(
                "SELECT id, workspace_id, canonical_post_id, budget_minor, currency, status, version, created_at, starts_at, ends_at, authority_confirmed, comment "
                "FROM vk_promo.promotion_requests WHERE workspace_id=%s AND id=%s",
                (scope.workspace_id, request_id),
            ).fetchone()
        if row is None:
            raise RequestError("request_not_found", 404)
        return _serialize(row)


def _serialize(row: dict) -> dict:
    row = dict(row)
    starts, ends = row.pop("starts_at"), row.pop("ends_at")
    return {
        **row,
        "format": "post",
        "period": {"starts_at": _utc(starts), "ends_at": _utc(ends)} if starts is not None else None,
        "id": str(row["id"]),
        "workspace_id": str(row["workspace_id"]),
        "created_at": _utc(row["created_at"]),
    }
