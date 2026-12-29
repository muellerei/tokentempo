"""The rhythm of the app: which source the matrix comes from and how many own days it carries."""

from __future__ import annotations

import unittest
from datetime import datetime
from unittest import mock

from helpers import DAY, TempHomeTestCase, WEEK

from tokentempo import forecasts, metering, paths
from tokentempo.config import Config
from tokentempo.forecast import rhythm
from tokentempo.forecasts import _choose_rhythm
from tokentempo.jsonio import write_json_atomic
from tokentempo.model import Snapshot, Window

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


class AnnouncedPeriodTests(TempHomeTestCase):
    """A week with the same work in every hour, once with hours 40 to the end at half rate."""

    RESETS_AT = int(NOW // 3600) * 3600
    START = RESETS_AT - WEEK
    HALF = (metering.Period(START + 40 * 3600, RESETS_AT, 0.5),)

    def _samples(self, periods: tuple) -> list:
        samples, used = [], 0.0
        for h in range(168):
            used += 1.0 * metering.tariff_at(self.START + h * 3600, periods)    # half of it still gets stored
            samples.append((self.START + (h + 1) * 3600, used, self.RESETS_AT))
        return samples

    def _record(self, samples: list) -> None:
        for ts, used, resets_at in samples:
            forecasts.store().record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, resets_at)}))

    def test_a_measured_gain_counts_in_the_tariff_of_its_hour(self) -> None:
        plain = rhythm(self._samples(()), self.RESETS_AT)
        self.assertEqual(rhythm(self._samples(self.HALF), self.RESETS_AT, self.HALF), plain)

    def test_both_ways_to_the_rhythm_use_the_announced_periods(self) -> None:
        plain = rhythm(self._samples(()), self.RESETS_AT)
        self._record(self._samples(self.HALF))
        with mock.patch.object(metering, "ANNOUNCED", self.HALF):
            self.assertEqual(forecasts.current_rhythm(self.RESETS_AT), plain)
            snapshot = Snapshot(self.RESETS_AT, "statusline", {})
            self.assertEqual(forecasts.build_forecasts(snapshot, self.RESETS_AT)[2], plain)

    def test_switched_off_neither_way_reads_the_list(self) -> None:
        self._record(self._samples(self.HALF))
        unconverted = rhythm(self._samples(self.HALF), self.RESETS_AT)
        snapshot = Snapshot(self.RESETS_AT, "statusline", {})
        off = Config(announced_periods=False)
        with mock.patch.object(metering, "ANNOUNCED", self.HALF):
            self.assertEqual(forecasts.current_rhythm(self.RESETS_AT, off), unconverted)
            self.assertEqual(forecasts.build_forecasts(snapshot, self.RESETS_AT, off)[2], unconverted)
            write_json_atomic(paths.config_file(), {"announced_periods": False})    # without one: the file's
            self.assertEqual(forecasts.current_rhythm(self.RESETS_AT), unconverted)


if __name__ == "__main__":
    unittest.main()
