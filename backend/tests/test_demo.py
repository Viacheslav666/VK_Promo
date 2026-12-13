import json
import socket
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler
from uuid import uuid4

import uvicorn

from vk_promo_demo.domain import DomainError, Status, validate_transition
from vk_promo_demo.main import create_app


class DomainTest(unittest.TestCase):
    def test_paid_reviewed_campaign_and_reconciled_report(self):
        path = [
            (Status.AWAITING_PAYMENT, Status.SUBMITTED, {"payment_confirmed": True}),
            (Status.SUBMITTED, Status.REVIEWING, {}),
            (Status.REVIEWING, Status.APPROVED, {"review_confirmed": True}),
            (Status.APPROVED, Status.LAUNCHING, {}),
            (Status.LAUNCHING, Status.ACTIVE, {"campaign_confirmed": True}),
            (Status.ACTIVE, Status.RECONCILING, {"campaign_confirmed": True}),
            (Status.RECONCILING, Status.COMPLETED, {"final_report_confirmed": True}),
        ]
        for current, target, evidence in path:
            with self.subTest(current=current):
                self.assertEqual(validate_transition(current, target, **evidence), target)

    def test_unknown_launch_cannot_retry_or_ignore_stop_or_refund(self):
        self.assertEqual(validate_transition(Status.LAUNCHING, Status.NEEDS_REVIEW), Status.NEEDS_REVIEW)
        cases = [
            (Status.NEEDS_REVIEW, Status.LAUNCHING, {}),
            (Status.NEEDS_REVIEW, Status.ACTIVE, {"campaign_confirmed": True, "cancellation_requested": True}),
            (Status.NEEDS_REVIEW, Status.CANCELED, {"reason": "timeout"}),
            (Status.AWAITING_PAYMENT, Status.SUBMITTED, {}),
            (Status.RECONCILING, Status.COMPLETED, {}),
            (Status.COMPLETED, Status.ACTIVE, {"campaign_confirmed": True}),
        ]
        for current, target, evidence in cases:
            with self.subTest(current=current, target=target), self.assertRaises(DomainError):
                validate_transition(current, target, **evidence)
        self.assertEqual(
            validate_transition(
                Status.NEEDS_REVIEW, Status.STOP_REQUESTED, campaign_confirmed=True, cancellation_requested=True
            ),
            Status.STOP_REQUESTED,
        )
        self.assertEqual(
            validate_transition(Status.NEEDS_REVIEW, Status.CANCELED, reason="нет кампании", no_campaign_confirmed=True),
            Status.CANCELED,
        )


class DemoHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sock = socket.socket()
        cls.sock.bind(("127.0.0.1", 0))
        port = cls.sock.getsockname()[1]
        cls.base = f"http://127.0.0.1:{port}"
        cls.server = uvicorn.Server(uvicorn.Config(create_app(), log_level="error", lifespan="off"))
        cls.worker = threading.Thread(target=cls.server.run, kwargs={"sockets": [cls.sock]}, daemon=True)
        cls.worker.start()
        deadline = time.monotonic() + 5
        while not cls.server.started and time.monotonic() < deadline and cls.worker.is_alive():
            time.sleep(0.01)
        if not cls.server.started:
            cls.tearDownClass()
            raise RuntimeError("local demo HTTP listener failed to start")

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.worker.join(5)
        cls.sock.close()

    def call(self, endpoint, payload=None, key=None):
        headers = {"Content-Type": "application/json"}
        if key is not None:
            headers["Idempotency-Key"] = key
        raw = json.dumps(payload).encode() if payload is not None else None
        req = Request(self.base + endpoint, data=raw, headers=headers)
        try:
            with build_opener(ProxyHandler({})).open(req, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def test_http_create_and_read(self):
        self.assertEqual(self.call("/healthz"), (200, {"status": "ok", "mode": "demo"}))
        payload = {"object_url": "https://vk.com/wall-123_456", "budget_minor": 12500}
        code, result = self.call("/v1/demo/requests", payload, "basic")
        self.assertEqual(code, 201)
        self.assertEqual(
            result,
            {
                **payload, "id": result["id"], "canonical_post_id": "wall-123_456",
                "status": "awaiting_payment", "currency": "RUB", "version": 1,
            },
        )
        self.assertEqual(self.call(f"/v1/demo/requests/{result['id']}"), (200, result))
        self.assertEqual(self.call(f"/v1/demo/requests/{uuid4()}")[0], 404)

    def test_concurrent_replays_create_one_item(self):
        payload = {"object_url": "https://vk.com/wall-123_789", "budget_minor": 10000000}
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: self.call("/v1/demo/requests", payload, "parallel"), range(20)))
        self.assertTrue(all(code == 201 for code, _ in responses))
        self.assertEqual(len({result["id"] for _, result in responses}), 1)
        code, response = self.call("/v1/demo/requests", {**payload, "budget_minor": 50000}, "parallel")
        self.assertEqual((code, response["error"]["code"]), (409, "idempotency_conflict"))
        code, response = self.call("/v1/demo/requests", payload, "parallel-conflict")
        self.assertEqual((code, response["error"]["code"]), (409, "active_duplicate"))

    def test_validates_inputs_without_fetching_urls(self):
        payload = {"object_url": "https://vk.com/wall-1_2", "budget_minor": 10000}
        cases = [
            (payload, None),
            (payload, " "),
            ({**payload, "object_url": "https://vk.com.attacker.invalid/wall-1_2"}, "validation"),
            ({**payload, "object_url": "https://vk.com/wall1_2"}, "validation"),
            ({**payload, "object_url": "https://vk.com/wall-1_2?foo=bar"}, "validation"),
            ({**payload, "budget_minor": 9999}, "validation"),
            ({**payload, "budget_minor": 10000001}, "validation"),
            ({**payload, "budget_minor": "10000"}, "validation"),
            ({**payload, "budget_minor": 10000.0}, "validation"),
            ({**payload, "budget_minor": True}, "validation"),
            ({**payload, "unexpected": 1}, "validation"),
        ]
        for body, key in cases:
            with self.subTest(body=body, key=key):
                self.assertEqual(self.call("/v1/demo/requests", body, key)[0], 422)
        self.assertEqual(self.call("/v1/demo/requests", payload, "valid-minimum")[0], 201)

    def test_no_payment_or_launch_route_and_openapi_has_required_key(self):
        code, schema = self.call("/openapi.json")
        self.assertEqual(code, 200)
        self.assertNotIn("/v1/demo/payments", schema["paths"])
        self.assertNotIn("/v1/demo/requests/{request_id}/launch", schema["paths"])
        parameters = schema["paths"]["/v1/demo/requests"]["post"]["parameters"]
        self.assertTrue(any(p["in"] == "header" and p["name"] == "Idempotency-Key" and p["required"] for p in parameters))


if __name__ == "__main__":
    unittest.main()
