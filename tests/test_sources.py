from __future__ import annotations

import unittest

from helpers import TempHomeTestCase  # noqa: F401  (sets sys.path)
from tokentempo.sources import (SourceError, parse_statusline, parse_timestamp,
                                  parse_usage_response, plan_label)


class TimestampTests(unittest.TestCase):
    def test_formats(self) -> None:
        self.assertEqual(parse_timestamp(1738425600), 1738425600)
        self.assertEqual(parse_timestamp(1738425600000), 1738425600)
        self.assertEqual(parse_timestamp("2025-02-01T16:00:00Z"), 1738425600)
        self.assertEqual(parse_timestamp("2025-02-01T17:00:00+01:00"), 1738425600)
        self.assertIsNone(parse_timestamp("2025-02-01T16:00:00"))  # no timezone
        self.assertIsNone(parse_timestamp(None))
        self.assertIsNone(parse_timestamp(True))


class StatuslineTests(unittest.TestCase):
    def test_both_windows(self) -> None:
        payload = {"rate_limits": {
            "five_hour": {"used_percentage": 22.5, "resets_at": 1738425600},
            "seven_day": {"used_percentage": 41, "resets_at": 1738800000},
        }}
        snap = parse_statusline(payload, now=1738420000)
        self.assertEqual(set(snap.windows), {"five_hour", "seven_day"})
        self.assertEqual(snap.windows["five_hour"].used_pct, 22.5)
        self.assertEqual(snap.source, "statusline")

    def test_weekly_only(self) -> None:
        payload = {"rate_limits": {"seven_day": {"used_percentage": 10, "resets_at": 1738800000}}}
        self.assertEqual(set(parse_statusline(payload).windows), {"seven_day"})

    def test_missing_rate_limits(self) -> None:
        self.assertIsNone(parse_statusline({"model": {"id": "x"}}))
        self.assertIsNone(parse_statusline(None))
        self.assertIsNone(parse_statusline({"rate_limits": {"seven_day": {"used_percentage": 5}}}))


class UsageResponseTests(unittest.TestCase):
    def test_parse(self) -> None:
        payload = {"five_hour": None,
                   "seven_day": {"utilization": 74.0, "resets_at": "2026-12-01T08:00:00Z"},
                   "seven_day_omelette": {"utilization": 7}}
        snap = parse_usage_response(payload)
        self.assertEqual(set(snap.windows), {"seven_day"})
        self.assertEqual(snap.source, "api")

    def test_empty(self) -> None:
        with self.assertRaises(SourceError):
            parse_usage_response({"five_hour": None})


class PlanTests(unittest.TestCase):
    def test_labels(self) -> None:
        self.assertEqual(plan_label({"subscriptionType": "max", "rateLimitTier": "default_claude_max_20x"}), "Max 20x")
        self.assertEqual(plan_label({"subscriptionType": "pro", "rateLimitTier": ""}), "Pro")
        self.assertIsNone(plan_label({"subscriptionType": ""}))
        self.assertIsNone(plan_label(None))


if __name__ == "__main__":
    unittest.main()
