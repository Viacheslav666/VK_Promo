"""Integration suite runs only with a fresh disposable local PostgreSQL cluster."""
import os
import secrets
import socket
import subprocess
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from vk_promo_production.repository import RequestError, RequestRepository, TrustedContext


@unittest.skipUnless(os.environ.get("VK_PROMO_RUN_POSTGRES_TESTS") == "1", "enable disposable PostgreSQL integration tests")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pgserver._commands import POSTGRES_BIN_PATH
        import psycopg
        from psycopg.conninfo import make_conninfo

        cls.tmp = TemporaryDirectory(prefix="vk-promo-pg-")
        cls.addClassCleanup(cls.tmp.cleanup)
        temp = Path(cls.tmp.name)
        pgdata = temp / "db"
        admin_secret = secrets.token_hex(24)
        runtime_secret = secrets.token_hex(24)
        pwfile = temp / "init-password"
        pwfile.write_text(admin_secret + "\n")
        subprocess.run(
            [str(POSTGRES_BIN_PATH / "initdb"), "-D", str(pgdata), "-U", "postgres",
             "--auth=scram-sha-256", f"--pwfile={pwfile}", "--encoding=UTF8", "--no-locale"],
            check=True, stdout=subprocess.DEVNULL,
        )
        pwfile.unlink()
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        log = (temp / "postgres.log").open("w+")
        cls.addClassCleanup(log.close)
        proc = subprocess.Popen(
            [str(POSTGRES_BIN_PATH / "postgres"), "-D", str(pgdata), "-h", "127.0.0.1",
             "-p", str(port), "-c", "unix_socket_directories=", "-c", "ssl=off"],
            stdout=log, stderr=subprocess.STDOUT,
        )
        def stop():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(8)
        cls.addClassCleanup(stop)
        admin_dsn = make_conninfo(host="127.0.0.1", port=port, dbname="postgres", user="postgres",
                                  password=admin_secret, connect_timeout=1)
        deadline = time.monotonic() + 10
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                psycopg.connect(admin_dsn).close()
                break
            except psycopg.OperationalError:
                time.sleep(0.1)
        else:
            raise RuntimeError(f"disposable PostgreSQL failed to start: {(temp / 'postgres.log').read_text()[-5000:]}")
        with psycopg.connect(admin_dsn, autocommit=True) as conn:
            conn.execute((Path(__file__).parents[1] / "migrations/0001_workspaces_requests.sql").read_text())
            from psycopg.sql import SQL, Literal
            conn.execute(SQL("CREATE ROLE vk_promo_ci LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD {}").format(Literal(runtime_secret)))
            conn.execute("GRANT vk_promo_runtime TO vk_promo_ci")
            cls.owner, cls.manager, cls.viewer, cls.other, cls.ws, cls.ws2 = (uuid4() for _ in range(6))
            for workspace in (cls.ws, cls.ws2):
                conn.execute("INSERT INTO vk_promo.workspaces(id,name) VALUES (%s,%s)", (workspace, "Синтетическое"))
            for workspace, actor, role in (
                (cls.ws, cls.owner, "owner"), (cls.ws, cls.manager, "manager"),
                (cls.ws, cls.viewer, "viewer"), (cls.ws2, cls.other, "owner"),
            ):
                conn.execute("INSERT INTO vk_promo.workspace_members VALUES (%s,%s,%s)", (workspace, actor, role))
            from hashlib import sha256
            from psycopg.types.json import Jsonb
            cls.legacy_id = uuid4()
            conn.execute(
                "INSERT INTO vk_promo.promotion_requests(id, workspace_id, created_by, canonical_post_id, budget_minor) "
                "VALUES (%s,%s,%s,%s,%s)", (cls.legacy_id, cls.ws, cls.owner, "wall-123_488", 12300)
            )
            conn.execute(
                "INSERT INTO vk_promo.request_idempotency "
                "(workspace_id,actor_id,key,request_hash,request_id,response) VALUES (%s,%s,%s,%s,%s,%s)",
                (cls.ws, cls.owner, "receipt-test-legacy", sha256(b"wall-123_488:12300").hexdigest(),
                 cls.legacy_id, Jsonb({"id": str(cls.legacy_id)})),
            )
            conn.execute((Path(__file__).parents[1] / "migrations/0002_request_payload.sql").read_text())
        cls.admin_dsn = admin_dsn
        cls.runtime_dsn = make_conninfo(admin_dsn, user="vk_promo_ci", password=runtime_secret)
        cls.repo = RequestRepository(cls.runtime_dsn)

    @staticmethod
    def _create(repo, *args, **changes):
        return repo.create(*args, **({"starts_at": "2026-12-15T10:00:00Z",
                                       "ends_at": "2026-12-16T10:00:00Z",
                                       "authority_confirmed": True} | changes))

    def test_idempotency_dedup_and_replay_conflict(self):
        scope = TrustedContext(self.owner, self.ws)
        post = "https://vk.com/wall-123_400"
        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(lambda _: self._create(self.repo, scope, "receipt-test-repeat", post, 12000), range(20)))
        self.assertEqual(1, len({r["id"] for r in rows}))
        self.assertTrue(all(r == rows[0] for r in rows))
        self.assertEqual("awaiting_payment", rows[0]["status"])
        independent_repo = RequestRepository(self.runtime_dsn)
        self.assertEqual(self._create(independent_repo, scope, "receipt-test-repeat", post, 12000), rows[0])
        with independent_repo._connect() as conn:
            independent_repo._set_scope(conn, scope)
            events = conn.execute(
                "SELECT request_version, event_type, to_status FROM vk_promo.request_events WHERE request_id=%s",
                (UUID(rows[0]["id"]),),
            ).fetchall()
        self.assertEqual(events, [{"request_version": 1, "event_type": "created", "to_status": "awaiting_payment"}])
        with self.assertRaises(RequestError) as caught:
            self._create(self.repo, scope, "receipt-test-repeat", post, 12001)
        self.assertEqual(caught.exception.code, "idempotency_conflict")
        with self.assertRaises(RequestError) as caught:
            self._create(self.repo, TrustedContext(self.manager, self.ws), "receipt-test-another", post, 12000)
        self.assertEqual(caught.exception.code, "active_duplicate")

    def test_round_trip_payload_and_key_conflicts(self):
        scope = TrustedContext(self.owner, self.ws)
        post = "https://vk.com/wall-123_487"
        key = "receipt-test-payload"
        result = self._create(self.repo, scope, key, post, 12000, comment=" \r\nfirst\rsecond\t")
        self.assertEqual(result["comment"], "first\nsecond")
        self.assertIs(result["authority_confirmed"], True)
        self.assertEqual(result["format"], "post")
        self.assertEqual(result["period"], {"starts_at":"2026-12-15T10:00:00Z", "ends_at":"2026-12-16T10:00:00Z"})
        self.assertEqual(self.repo.get(scope, UUID(result["id"])), result)
        self.assertEqual(self._create(self.repo, scope, key, post, 12000, comment="first\nsecond",
                                      starts_at="2026-12-15T10:00:00.000000Z"), result)
        for changes in ({"ends_at": "2026-12-17T10:00:00Z", "comment": "first\nsecond"}, {"comment": "changed"}):
            with self.assertRaises(RequestError) as caught:
                self._create(self.repo, scope, key, post, 12000, **changes)
            self.assertEqual(caught.exception.code, "idempotency_conflict")

    def test_legacy_migration_preserves_unknowns_and_refuses_unsafe_replay(self):
        scope = TrustedContext(self.owner, self.ws)
        legacy = self.repo.get(scope, self.legacy_id)
        self.assertIsNone(legacy["period"])
        self.assertEqual(legacy["format"], "post")
        self.assertIsNone(legacy["authority_confirmed"])
        self.assertIsNone(legacy["comment"])
        with self.assertRaises(RequestError) as caught:
            self._create(self.repo, scope, "receipt-test-legacy", "https://vk.com/wall-123_488", 12300)
        self.assertEqual((caught.exception.code, caught.exception.http_status), ("idempotency_conflict", 409))

    def test_workspace_isolation_and_read_only_viewer(self):
        first = TrustedContext(self.manager, self.ws)
        second = TrustedContext(self.other, self.ws2)
        viewer = TrustedContext(self.viewer, self.ws)
        confused = TrustedContext(self.other, self.ws)
        post = "https://vk.com/wall-123_401"
        row = self._create(self.repo, first, "receipt-test-create", post, 15000)
        another = self._create(self.repo, second, "receipt-test-create", post, 15000)
        self.assertNotEqual(row["id"], another["id"])
        self.assertEqual(self.repo.get(viewer, UUID(row["id"])), row)
        for scope in (second, confused):
            with self.subTest(scope=scope), self.assertRaises(RequestError) as caught:
                self.repo.get(scope, UUID(row["id"]))
            self.assertEqual(caught.exception.http_status, 404)
        for scope in (viewer, confused):
            with self.subTest(scope=scope), self.assertRaises(RequestError) as caught:
                self._create(self.repo, scope, "receipt-test-blocked", "https://vk.com/wall-123_402", 15000)
            self.assertEqual(caught.exception.http_status, 403)

    def test_migration_owner_dsn_is_refused_by_repository(self):
        scope = TrustedContext(self.owner, self.ws)
        with self.assertRaisesRegex(RuntimeError, "restricted, non-owner"):
            RequestRepository(self.admin_dsn).get(scope, uuid4())

    def test_rls_blocks_unfiltered_sql_and_clears_after_commit(self):
        import psycopg
        from psycopg.errors import InsufficientPrivilege

        scope = TrustedContext(self.manager, self.ws)
        self._create(self.repo, scope, "receipt-test-direct", "https://vk.com/wall-123_403", 20000)
        with psycopg.connect(self.runtime_dsn, autocommit=True) as conn:
            query = "SELECT DISTINCT workspace_id FROM vk_promo.promotion_requests"
            self.assertEqual(conn.execute(query).fetchall(), [])
            with conn.transaction():
                RequestRepository._set_scope(conn, scope)
                self.assertEqual(conn.execute(query).fetchall(), [(self.ws,)])
            self.assertEqual(conn.execute(query).fetchall(), [])
            self.assertEqual(conn.execute("SELECT * FROM vk_promo.request_events").fetchall(), [])
            with self.assertRaises(InsufficientPrivilege), conn.transaction():
                RequestRepository._set_scope(conn, scope)
                conn.execute("UPDATE vk_promo.promotion_requests SET status='active'")
            with self.assertRaises(InsufficientPrivilege), conn.transaction():
                RequestRepository._set_scope(conn, scope)
                conn.execute(
                    "INSERT INTO vk_promo.promotion_requests "
                    "(id,workspace_id,created_by,canonical_post_id,budget_minor) VALUES (%s,%s,%s,%s,%s)",
                    (uuid4(), self.ws2, self.manager, "wall-123_999", 10000),
                )
