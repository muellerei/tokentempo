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


class OwnEntriesTests(unittest.TestCase):
    """The user's own periods, joined with the list and what was found."""

    LIST = (_span(1000, 1200),)
    NOW = 1300 * 3600

    def combined(self, own=(), lasting=(), found=(), listed=None) -> metering.Periods:
        return metering.combined(self.LIST if listed is None else listed, found, own,
                                 [(h * 3600, f) for h, f in lasting], self.NOW)

    @staticmethod
    def shown(periods: metering.Periods) -> list:
        return [(s.start // 3600, s.end // 3600, s.factor, s.source) for s in periods.shown]

    def test_in_its_hours_an_entry_with_an_end_counts_instead_of_the_list(self) -> None:
        periods = self.combined(own=(_span(1100, 1300, 4.0),))
        self.assertEqual(tuple(periods.converting), (_span(1000, 1100), _span(1100, 1300, 4.0)))
        self.assertEqual(self.shown(periods), [(1000, 1200, 0.5, "announced"), (1100, 1300, 4.0, "own")])

    def test_the_same_data_as_the_list_compute_the_same(self) -> None:
        self.assertEqual(tuple(self.combined(own=self.LIST, listed=()).converting), self.LIST)

    def test_a_factor_of_one_says_the_announced_period_did_not_apply(self) -> None:
        periods = self.combined(own=(_span(1000, 1200, 1.0),))
        self.assertEqual(tuple(periods.converting), ())
        self.assertEqual(self.shown(periods), [(1000, 1200, 1.0, "own")])
        periods = self.combined(own=(_span(1050, 1100, 1.0),))
        self.assertEqual(tuple(periods.converting), (_span(1000, 1050), _span(1100, 1200)))

    def test_a_lasting_one_counts_on_top_and_reaches_400_days_in_whole_weeks(self) -> None:
        periods = self.combined(lasting=[(1100, 4.0)])
        end = 1100 + 168 * -(-(1300 + 400 * 24 - 1100) // 168)
        self.assertEqual(tuple(periods.converting), (_span(1000, 1100), _span(1100, 1200, 2.0), _span(1200, end, 4.0)))
        self.assertEqual(self.shown(periods), [(1000, 1200, 0.5, "announced")])
        self.assertEqual(list(periods.lasting), [(1100 * 3600, 4.0)])

    def test_the_end_of_a_lasting_one_does_not_move_every_hour(self) -> None:
        first = metering.combined((), (), (), [(1100 * 3600, 4.0)], self.NOW)
        later = metering.combined((), (), (), [(1100 * 3600, 4.0)], self.NOW + 3600)
        self.assertEqual(first, later)

    def test_a_lasting_one_ahead_of_time_still_has_a_week(self) -> None:
        start = 1300 + 500 * 24
        periods = self.combined(lasting=[(start, 2.0)], listed=())
        self.assertEqual(tuple(periods.converting), (_span(start, start + 168, 2.0),))

    def test_lasting_ones_multiply_and_a_tariff_of_one_is_no_period(self) -> None:
        periods = self.combined(lasting=[(1000, 2.0)])
        self.assertEqual(periods.converting[0].start, 1200 * 3600)     # 0.5 * 2 in the announced hours
        periods = self.combined(lasting=[(500, 10.0), (600, 0.1)], listed=())
        self.assertEqual(periods.converting[0], _span(500, 600, 10.0))
        self.assertEqual(metering.tariffs(periods.converting, 599, 3), [10.0, 1.0, 1.0])
        self.assertEqual(metering.tariff_at(self.NOW + 300 * 86400, periods.converting), 1.0)

    def test_a_find_that_reaches_within_a_day_of_an_own_factor_is_not_converted(self) -> None:
        own = (_span(500, 600, 4.0),)
        for found, counts in ((_span(624, 700, 0.6), False), (_span(625, 700, 0.6), True),
                              (_span(400, 476, 0.6), False), (_span(400, 475, 0.6), True),
                              (_span(550, 800, 0.6), False), (_span(300, 900, 0.6), False)):
            with self.subTest(found=found):
                periods = self.combined(own=own, found=(found,), listed=())
                self.assertEqual(found in periods.converting, counts)
                self.assertEqual("detected" in [s.source for s in periods.shown], counts)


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
