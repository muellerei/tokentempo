"""The rhythm of the app: which source the matrix comes from and how many own days it carries."""

from __future__ import annotations

import unittest
from datetime import datetime

from helpers import DAY, shaped_week  # noqa: F401  (puts src on the path)

from tokentempo.forecasts import _choose_rhythm

NOW = datetime(2026, 12, 9, 14, 30).timestamp()  # a Wednesday, local time
LOGS = {"start_hour": int(NOW // 3600) - 48, "values": [1.0] * 48}


def own_samples(days: int):
    """One sample per day on `days` distinct calendar days ending today."""
    resets_at = int(NOW) + 3 * DAY
    return [(int(NOW) - k * DAY, 10.0 + k, resets_at) for k in range(days)]


class OwnDaysTests(unittest.TestCase):
    def test_logs_without_own_measurement_carry_zero_own_days(self) -> None:
        result = _choose_rhythm([], LOGS, NOW)
        self.assertEqual(result["source"], "logs")
        self.assertEqual(result["own_days"], 0)

    def test_logs_carry_the_calendar_days_of_the_own_measurement(self) -> None:
        result = _choose_rhythm(own_samples(5), LOGS, NOW)
        self.assertEqual(result["source"], "logs")
        self.assertEqual(result["own_days"], 5)

    def test_own_measurement_has_neither_source_nor_own_days(self) -> None:
        result = _choose_rhythm(own_samples(14), LOGS, NOW)
        self.assertNotIn("source", result)
        self.assertNotIn("own_days", result)

    def test_own_measurement_below_14_days_without_logs_has_no_own_days(self) -> None:
        self.assertNotIn("own_days", _choose_rhythm(own_samples(3), None, NOW))


if __name__ == "__main__":
    unittest.main()
