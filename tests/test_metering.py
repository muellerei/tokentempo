"""Announced periods: the list and how past weeks are converted to the tariff of another week."""

from __future__ import annotations

import unittest

from helpers import WEEK

from tokentempo import metering
from tokentempo.forecast import WeekHistory

RESET = 1_800_000_000      # a full hour
START = RESET - WEEK       # start of the week to convert from and to


def _half(start: int, from_h: int, to_h: int) -> tuple:
    return (metering.Period(start + from_h * 3600, start + to_h * 3600, 0.5),)


class AnnouncedListTests(unittest.TestCase):
    def test_entries_are_full_hours_in_order_without_overlap(self) -> None:
        previous_end = 0
        for period in metering.ANNOUNCED:
            self.assertEqual((period.start % 3600, period.end % 3600), (0, 0))
            self.assertLess(period.start, period.end)
            self.assertTrue(0.05 <= period.factor <= 20)
            self.assertGreaterEqual(period.start, previous_end)
            previous_end = period.end
        self.assertGreater(previous_end, 0)


class FirstValueTests(unittest.TestCase):
    """The first value above 0 holds all hours before it, so it is converted by what happened in them."""

    def _converted(self, first: int, to_h: int, log_hours=None, first_idx: int = 0) -> float:
        week = WeekHistory(RESET, [0.0] * first + [45.0] * (169 - first), first_idx)
        # the week to convert into starts one week later and has no period
        weeks, _, _ = metering.in_tariff_of(RESET, [week], log_hours, _half(START, 0, to_h))
        return weeks[0].hourly[first]

    def test_without_logs_every_hour_before_it_counts_alike(self) -> None:
        self.assertAlmostEqual(self._converted(84, 42, first_idx=84), 60.0)
        self.assertAlmostEqual(self._converted(40, 20), 60.0)      # not a late start, converted all the same

    def test_with_logs_the_hours_count_by_their_activity(self) -> None:
        log = {"start_hour": START // 3600, "values": [1.0] * 42 + [3.0] * 126}
        # own tariff: 0.5 * 42 + 3 * 42 = 147 against 168
        self.assertAlmostEqual(self._converted(84, 42, log, 84), 45.0 * 168 / 147)


class ResetTimeTests(unittest.TestCase):
    def test_a_reset_one_second_before_the_hour_gives_the_same_values(self) -> None:
        hourly = [min(h, 100) * 0.5 for h in range(169)]
        hourly[100:] = [0.0] * 69       # reset to 0 in mid-week
        results = []
        for offset in (0, -1):
            weeks, _, repriced = metering.in_tariff_of(
                RESET + offset, [WeekHistory(RESET + offset, list(hourly))], None, _half(START, 10, 60))
            self.assertEqual(repriced, 1)
            results.append(weeks[0].hourly)
        self.assertEqual(results[0], results[1])
        # 0.5 per hour as reported, twice that for the 50 hours at half rate
        self.assertAlmostEqual(results[0][99], 99 * 0.5 + 50 * 0.5)
        self.assertEqual(results[0][100:], [0.0] * 69)


if __name__ == "__main__":
    unittest.main()
