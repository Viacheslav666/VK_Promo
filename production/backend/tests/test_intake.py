import unittest

from vk_promo_production.repository import Intake, RequestError, RequestRepository


PERIOD = ("2026-12-15T10:00:00Z", "2026-12-16T10:00:00Z", True)


class IntakeTests(unittest.TestCase):
    def test_exact_url_and_budget_boundaries(self):
        for budget in (10000, 10000000):
            item = Intake.validate("https://vk.com/wall-123_456", budget, *PERIOD)
            self.assertEqual(item.canonical_post_id, "wall-123_456")
            self.assertEqual(item.budget_minor, budget)

    def test_undesired_links_and_budget_types(self):
        for url in (
            "https://vk.com.alt.invalid/wall-123_456", "http://vk.com/wall-123_456",
            "https://vk.com/wall123_456", "https://vk.com/wall-123_456?stray=1",
        ):
            with self.subTest(url=url), self.assertRaises(RequestError) as caught:
                Intake.validate(url, 10000, *PERIOD)
            self.assertEqual(caught.exception.code, "invalid_object_url")
        for budget in (True, "10000", 10000.0, 9999, 10000001):
            with self.subTest(budget=budget), self.assertRaises(RequestError) as caught:
                Intake.validate("https://vk.com/wall-123_456", budget, *PERIOD)
            self.assertEqual(caught.exception.code, "invalid_budget")

    def test_fingerprints_and_missing_dsn(self):
        a = Intake.validate("https://vk.com/wall-123_456", 10000, *PERIOD)
        b = Intake.validate("https://vk.com/wall-123_456", 10001, *PERIOD)
        self.assertEqual(a.fingerprint(), a.fingerprint())
        self.assertNotEqual(a.fingerprint(), b.fingerprint())
        with self.assertRaises(ValueError):
            RequestRepository("")
