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
        self.assertEqual(set(parse_statusline(payload, now=1738700000).windows), {"seven_day"})

    def test_expired_window_is_dropped_and_valid_one_stays(self) -> None:
        payload = {"rate_limits": {
            "five_hour": {"used_percentage": 80, "resets_at": 1738420000},
            "seven_day": {"used_percentage": 41, "resets_at": 1738800000},
        }}
        snap = parse_statusline(payload, now=1738420000)   # reset exactly now counts as expired
        self.assertEqual(set(snap.windows), {"seven_day"})

    def test_only_expired_windows_means_no_data(self) -> None:
        payload = {"rate_limits": {"seven_day": {"used_percentage": 80, "resets_at": 1738400000}}}
        self.assertIsNone(parse_statusline(payload, now=1738420000))

    def test_missing_rate_limits(self) -> None:
        self.assertIsNone(parse_statusline({"model": {"id": "x"}}))
        self.assertIsNone(parse_statusline(None))
        self.assertIsNone(parse_statusline({"rate_limits": {"seven_day": {"used_percentage": 5}}}))


class UsageResponseTests(unittest.TestCase):
    def test_parse(self) -> None:
        payload = {"five_hour": None,
                   "seven_day": {"utilization": 74.0, "resets_at": "2026-12-01T08:00:00Z"},
                   "seven_day_omelette": {"utilization": 7}}
        snap = parse_usage_response(payload, now=1796000000)
        self.assertEqual(set(snap.windows), {"seven_day"})
        self.assertEqual(snap.source, "api")

    def test_expired_window_is_dropped_and_valid_one_stays(self) -> None:
        payload = {"five_hour": {"utilization": 90, "resets_at": 1738420000},
                   "seven_day": {"utilization": 10, "resets_at": 1738800000}}
        snap = parse_usage_response(payload, now=1738420000)
        self.assertEqual(set(snap.windows), {"seven_day"})

    def test_only_expired_windows_is_an_error(self) -> None:
        with self.assertRaises(SourceError):
            parse_usage_response({"seven_day": {"utilization": 90, "resets_at": 1738400000}}, now=1738420000)

    def test_empty(self) -> None:
        with self.assertRaises(SourceError):
            parse_usage_response({"five_hour": None})


class SharedCacheTests(TempHomeTestCase):
    def test_expired_window_in_cache_is_dropped_and_valid_one_stays(self) -> None:
        import json
        import os
        from pathlib import Path
        from tokentempo.sources import read_shared_cache
        now = 1796000000
        path = Path(os.environ["TOKENTEMPO_HOME"]) / "other.json"
        path.write_text(json.dumps({"five_hour": {"utilization": 90, "resets_at": now - 10},
                                    "seven_day": {"utilization": 10, "resets_at": now + 86400}}))
        os.utime(path, (now - 60, now - 60))
        snap = read_shared_cache([str(path)], now, 1800)
        self.assertEqual(set(snap.windows), {"seven_day"})
        self.assertEqual(snap.observed_at, now - 60)


class PlanTests(unittest.TestCase):
    def test_labels(self) -> None:
        self.assertEqual(plan_label({"subscriptionType": "max", "rateLimitTier": "default_claude_max_20x"}), "Max 20x")
        self.assertEqual(plan_label({"subscriptionType": "pro", "rateLimitTier": ""}), "Pro")
        self.assertIsNone(plan_label({"subscriptionType": ""}))
        self.assertIsNone(plan_label(None))


if __name__ == "__main__":
    unittest.main()
