"""Announced periods: the list and how past weeks are converted to the tariff of another week."""

from __future__ import annotations

import unittest

from helpers import WEEK

from tokentempo import metering
from tokentempo.forecast import WeekHistory, measured_weeks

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


def _span(from_h: int, to_h: int, factor: float = 0.5) -> metering.Period:
    return metering.Period(from_h * 3600, to_h * 3600, factor)


class CombinedTests(unittest.TestCase):
    """The announced list and the periods found in the own data, as one list to compute with."""

    LIST = (_span(1000, 1200),)

    def converting(self, *found: metering.Period) -> tuple:
        return tuple(metering.combined(self.LIST, found).converting)

    def shown(self, *found: metering.Period) -> list:
        return [(s.start // 3600, s.end // 3600, s.factor, s.source)
                for s in metering.combined(self.LIST, found).shown]

    def test_without_a_find_the_list_comes_out_as_it_is(self) -> None:
        both = metering.combined(self.LIST, ())
        self.assertIs(both.converting, self.LIST)
        self.assertEqual(self.shown(), [(1000, 1200, 0.5, "announced")])

    def test_a_find_elsewhere_is_added_in_order(self) -> None:
        found = _span(500, 600, 0.6)
        self.assertEqual(self.converting(found), (found, self.LIST[0]))
        self.assertEqual(self.shown(found), [(500, 600, 0.6, "detected"), (1000, 1200, 0.5, "announced")])

    def test_edges_of_less_than_a_day_beyond_the_list_fall_away(self) -> None:
        for found in (_span(977, 1223, 0.6), _span(1000, 1200, 0.6), _span(1050, 1100, 0.6)):
            with self.subTest(found=found):
                self.assertEqual(self.converting(found), self.LIST)
                self.assertEqual(self.shown(found), [(1000, 1200, 0.5, "announced")])

    def test_a_day_or_more_beyond_the_list_is_converted(self) -> None:
        for found, extra in ((_span(976, 1100, 0.6), (976, 1000)), (_span(1100, 1224, 0.6), (1200, 1224))):
            with self.subTest(found=found):
                self.assertIn(_span(*extra, 0.6), self.converting(found))
                self.assertIn((*extra, 0.6, "detected"), self.shown(found))

    def test_only_what_lies_beyond_the_list_counts_and_the_list_goes_first(self) -> None:
        self.assertEqual(self.converting(_span(990, 1368, 0.6)), (self.LIST[0], _span(1200, 1368, 0.6)))
        self.assertEqual(self.shown(_span(990, 1368, 0.6)),
                         [(1000, 1200, 0.5, "announced"), (1200, 1368, 0.6, "detected")])

    def test_neighbours_with_the_same_factor_become_one_period_but_stay_two_sources(self) -> None:
        self.assertEqual(self.converting(_span(1000, 1368)), (_span(1000, 1368),))
        self.assertEqual(self.shown(_span(1000, 1368)),
                         [(1000, 1200, 0.5, "announced"), (1200, 1368, 0.5, "detected")])

    def test_a_short_gap_between_two_entries_of_the_list_is_no_edge(self) -> None:
        entries = (_span(1000, 1200), _span(1210, 1300))
        converting = metering.combined(entries, (_span(900, 1400, 0.6),)).converting
        self.assertIn(_span(1200, 1210, 0.6), converting)

    def test_a_short_find_of_its_own_is_no_edge(self) -> None:
        self.assertEqual(self.converting(_span(500, 510, 0.6))[0], _span(500, 510, 0.6))

    def test_two_finds_never_share_an_hour(self) -> None:
        self.assertEqual(metering.combined((), (_span(100, 200, 0.6), _span(150, 250, 0.4))).converting,
                         (_span(100, 200, 0.6), _span(200, 250, 0.4)))


class WeekPeriodsTests(unittest.TestCase):
    def test_only_periods_that_share_an_hour_with_the_week_touch_it(self) -> None:
        before, first_hour = _half(START, -5, 0) + _half(START, 0, 1)
        last_hour, after = _half(START, 167, 168) + _half(START, 168, 170)
        periods = (before, first_hour, last_hour, after)
        # resets also arrive one second before the full hour
        for start in (START, START - 1):
            found = metering.week_periods(start, START, periods)
            self.assertEqual([entry["start"] for entry in found], [first_hour.start, last_hour.start])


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


    def test_a_log_that_misses_some_of_these_hours_does_not_say_how_they_were_spread(self) -> None:
        late = {"start_hour": START // 3600 + 20, "values": [1.0] * 148}      # begins after the period
        ended = {"start_hour": START // 3600, "values": [1.0] * 20}           # ends with the period
        for log in (late, ended):
            with self.subTest(start_hour=log["start_hour"]):
                self.assertAlmostEqual(self._converted(40, 20, log), 60.0)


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


class NormalTariffTests(unittest.TestCase):
    def test_the_last_stop_counts_as_reported_and_in_the_normal_tariff(self) -> None:
        # at the limit from hour 50, reset to 0 in hour 80, at the limit again from hour 130
        level = [min(100.0, 2.0 * h) if h < 80 else min(100.0, 2.0 * (h - 80)) for h in range(169)]
        samples = [(START + h * 3600, level[h], RESET) for h in range(1, 169)]
        reported = measured_weeks(samples, RESET)
        self.assertEqual(reported[0].stop_idx, 130)
        elsewhere = _half(START + 9 * WEEK, 0, 168)
        self.assertEqual(metering.in_normal(reported, None, elsewhere)[0].stop_idx, 130)

    def test_a_week_beyond_the_limit_stays_at_it_in_every_hour(self) -> None:
        # 75 points reported at half rate are 150 in the normal tariff, before and after a reset to 0
        level = [min(h, 100) * 0.75 for h in range(101)] + [0.0] + [h * 1.0 for h in range(1, 68)]
        week = metering.in_normal([WeekHistory(RESET, level)], None, _half(START, 0, 168))[0]
        self.assertEqual(week.hourly[99], 100.0)
        self.assertEqual(max(week.hourly), 100.0)
        self.assertEqual((week.hourly[101], week.stop_idx), (0.0, 151))

    def test_an_hour_beyond_the_limit_is_held_at_it_even_if_the_week_ended_below(self) -> None:
        level = [0.8 * h for h in range(101)] + [0.1 * h for h in range(68)]   # 160 at hour 100, then a reset
        week = metering.in_normal([WeekHistory(RESET, level)], None, _half(START, 0, 168))[0]
        self.assertEqual((max(week.hourly), week.stop_idx), (100.0, None))
        self.assertAlmostEqual(week.end_value, 13.4)


if __name__ == "__main__":
    unittest.main()
