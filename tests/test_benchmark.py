"""The daily bench: errors per rule on a fixed fixture, cases by distance, no look-ahead, coverage, jumps."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

from helpers import TempHomeTestCase, WEEK, shaped_week

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import benchmark, metering  # noqa: E402
from tokentempo.forecast import MIN_WEEKS_STAGE2, blend, KnownPast, WeekHistory, measured_weeks  # noqa: E402
from tokentempo.benchmark import (BENCH_VERSION, CANDIDATES, Case, _case_predictions, _cases_by_distance, _distance_table, _first_day_value, _hint, case_hits,  # noqa: E402
                                   coverage_by_day, format_table, jump_share, run)
from tokentempo.i18n import Translator  # noqa: E402

FIRST_HOUR = 400000
RESET = (FIRST_HOUR + 7 * 168) * 3600      # the running window starts after six fixture weeks


def fixture_log(weeks: int = 7) -> dict:
    """Weekly pattern with a different strength and noise per week, from a fixed generator."""
    strength = [1.0, 1.6, 0.7, 1.2, 0.9, 1.4, 1.1, 0.8, 1.3, 1.0]
    values, seed = [], 12345
    for w in range(weeks):
        for h in range(168):
            seed = (seed * 1103515245 + 12345) % 2 ** 31
            day, hour = divmod(h, 24)
            base = (1.0 if 9 <= hour <= 18 else 0.3 if 19 <= hour <= 22 else 0.0) * (1.0 if day < 5 else 0.25)
            values.append(round(base * strength[w % 10] * (0.6 + 0.8 * seed / 2 ** 31) * 100, 3))
    return {"start_hour": FIRST_HOUR, "values": values}


class ReferenceTests(unittest.TestCase):
    """Same numbers as an independent script on the same fixture (mean relative error in % per day 1 to 6)."""

    def test_errors_per_rule_and_day_match_the_reference(self) -> None:
        anchor = [(RESET - WEEK + 3600, 1.0, RESET)]
        result = run(anchor, fixture_log(), RESET - WEEK + 30 * 3600)
        reference = {
            "blend": [10.607, 7.087, 5.953, 3.696, 1.378, 0.719],
            "share": [3.359, 3.487, 1.164, 0.756, 0.392, 0.254],
            "amount": [26.896, 19.714, 14.008, 8.001, 2.845, 1.453],
            "linear": [14.891, 19.634, 23.259, 24.464, 20.478, 7.548],
        }
        for name, expected in reference.items():
            for day, value in enumerate(expected):
                with self.subTest(name=name, day=day + 1):
                    self.assertAlmostEqual(result["candidates"][name]["by_day_log"][day], value, delta=0.05)


class BenchResultTests(unittest.TestCase):
    def test_result_names_the_fixed_candidates_and_versions_the_format(self) -> None:
        result = run([(RESET - WEEK + 3600, 1.0, RESET)], fixture_log(), RESET - WEEK + 30 * 3600)
        self.assertEqual(result["bench_version"], BENCH_VERSION)
        self.assertEqual(result["generated_at"], RESET - WEEK + 30 * 3600)
        self.assertEqual(tuple(result["candidates"]),
                         ("blend", "share", "amount", "linear", "previous_end", "mean_end"))
        self.assertNotIn("now", result["candidates"])
        for entry in result["candidates"].values():
            self.assertEqual(len(entry["by_day"]), 6)
            self.assertIn("by_week", entry)
        self.assertEqual(len(result["coverage_by_day"]), 7)
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_without_samples_and_logs_nothing_is_measured(self) -> None:
        result = run([], None, RESET)
        self.assertEqual(result["by_distance"], {})
        self.assertEqual(result["coverage_by_day"], [None] * 7)
        self.assertIsNone(result["hint"])
        self.assertEqual(result["jump_share"], {"total": None, "by_week": {}})

    def test_measured_weeks_are_scored_and_count_in_place_of_their_log_form(self) -> None:
        weeks = [(RESET - 3 * WEEK, 60, 1.0), (RESET - 2 * WEEK, 90, 1.3), (RESET - WEEK, 70, 0.8)]
        samples = [s for r, e, p in weeks[:2] for s in shaped_week(r, e, p)]
        result = run(samples + [(RESET - 3600, 5.0, RESET + WEEK)], None, RESET)
        # no log and a single earlier week: nothing to compare with yet
        self.assertEqual(sorted(result["candidates"]["blend"]["by_week"]), [])
        samples = [s for r, e, p in [(RESET - 4 * WEEK, 50, 1.1)] + weeks for s in shaped_week(r, e, p)]
        result = run(samples + [(RESET - 3600, 5.0, RESET + WEEK)], None, RESET)
        self.assertEqual(sorted(result["candidates"]["blend"]["by_week"]), [str(RESET - 2 * WEEK), str(RESET - WEEK)])
        self.assertIsNotNone(result["candidates"]["previous_end"]["by_day"][0])

    def test_a_week_with_zero_values_does_not_break_the_run(self) -> None:
        flat = [(RESET - 2 * WEEK - (168 - h) * 3600, 0.0, RESET - 2 * WEEK) for h in range(1, 169)]
        samples = flat + shaped_week(RESET - WEEK, 60) + [(RESET - 3600, 5.0, RESET + WEEK)]
        run(samples, None, RESET)


class DistanceTests(unittest.TestCase):
    def test_mean_over_start_days_not_over_cases(self) -> None:
        def case(day: int, error: float) -> Case:
            return Case(1, day, 1, error, 50.0, 50.0, None)
        table = _distance_table([case(0, 1.0), case(0, 1.0), case(0, 4.0), case(1, 4.0)])
        self.assertEqual(table["1"], {"e": 3.0, "n": 2})
        self.assertNotIn("2", table)

    def test_a_full_week_teaches_seven_start_days_at_distance_one_and_one_at_seven(self) -> None:
        samples = shaped_week(RESET - 2 * WEEK, 60) + shaped_week(RESET - WEEK, 80, 1.2)
        table = run(samples + [(RESET - 3600, 5.0, RESET + WEEK)], None, RESET)["by_distance"]
        self.assertEqual(table["1"]["n"], 7)
        self.assertEqual(table["7"]["n"], 1)

    def test_a_target_of_zero_points_counts_the_full_forecast_as_error(self) -> None:
        # the reading is 10 at hour 6 and 0 at every other hour (an idle session sent an old value)
        hourly = [0.0] * 169
        hourly[6] = 10.0
        cases, skipped = _cases_by_distance(WeekHistory(1, hourly), 30, lambda s: [[0.5 * h for h in range(169)]])
        table = _distance_table(cases)
        # from hour 6 the forecast for hour t is 10 + 0.5 * (t - 6) * sqrt(10 / 3), the target is 0, so the
        # error is the forecast itself; nine cases start on day 0 (the other six have used 0 and forecast 0)
        forecast = [10 + 0.5 * (t - 6) * (10 / 3) ** 0.5 for t in (12, 18, 24, 30)]
        day_zero = sum(forecast) / 9
        self.assertGreater(day_zero, 10.0)
        self.assertEqual(table["1"]["n"], 2)
        self.assertAlmostEqual(table["1"]["e"], day_zero / 2, places=3)   # start day 1 had error 0

    def test_a_case_without_comparison_counts_as_skipped(self) -> None:
        quiet = [(RESET - 2 * WEEK - (168 - h) * 3600, 0.0 if h < 160 else 10.0, RESET - 2 * WEEK)
                 for h in range(1, 169)]
        result = run(quiet + shaped_week(RESET - WEEK, 60), None, RESET)
        self.assertGreater(result["skipped"], 0)

    def test_the_running_week_takes_part(self) -> None:
        now = RESET - WEEK + 60 * 3600
        current = [(RESET - WEEK + h * 3600, 40.0 * h / 168, RESET) for h in range(1, 61)]
        past = shaped_week(RESET - WEEK, 70)   # a finished week before the running one
        past = [(t - WEEK, u, r - WEEK) for t, u, r in past]
        result = run(past + current, None, now)
        self.assertEqual(result["by_distance"]["1"]["n"], 3)   # start days 0 to 2 of the running week


class LeakageTests(unittest.TestCase):
    def _history(self, scale_later: float = 1.0):
        log = fixture_log(6)
        samples = []
        for n in range(4):
            reset = RESET - WEEK - (3 - n) * WEEK       # four finished weeks inside the log
            factor = scale_later if n >= 2 else 1.0
            samples += [(t, u * factor, r) for t, u, r in shaped_week(reset, 60 + 10 * n, 1.0 + 0.1 * n)]
        return KnownPast(measured_weeks(samples, RESET), log), log

    def test_levels_and_k_of_a_week_do_not_see_it_or_later_weeks(self) -> None:
        plain, _ = self._history()
        altered, _ = self._history(scale_later=3.0)
        for i in (1, 2):
            start = plain.measured[i].resets_at - WEEK
            self.assertEqual(plain.levels(i, start, None, 84), altered.levels(i, start, None, 84), i)
        self.assertNotEqual(plain._k[3], altered._k[3])    # k for week 3 does include weeks 0 to 2

    def test_a_week_is_never_among_its_own_levels(self) -> None:
        samples = shaped_week(RESET - 3 * WEEK, 60) + shaped_week(RESET - 2 * WEEK, 80) + shaped_week(RESET - WEEK, 70)
        history = KnownPast(measured_weeks(samples, RESET), None)
        week = history.measured[2]
        levels = history.levels(2, week.resets_at - WEEK, week.hourly, 84)
        self.assertEqual(levels, [history.measured[0].hourly, history.measured[1].hourly])

    def test_cold_start_uses_the_week_only_up_to_the_start_hour(self) -> None:
        log = fixture_log(7)
        start = RESET - WEEK
        week = WeekHistory(RESET, [40.0 * min(h, 100) / 100 for h in range(169)])
        later = WeekHistory(RESET, [week.hourly[h] if h <= 48 else week.hourly[h] * 5 for h in range(169)])
        a = KnownPast([week], log).levels(0, start, week.hourly, 48)
        b = KnownPast([week], log).levels(0, start, later.hourly, 48)
        self.assertEqual(a, b)
        self.assertGreater(len(a), 0)


class LimitTests(unittest.TestCase):
    """A week that ended at the limit is only known to have needed at least 100 %."""

    FIRST = RESET - 3 * WEEK

    def _history(self, level_at) -> KnownPast:
        """Two even weeks to 80 %, then one reading `level_at(hour)` percent."""
        samples = [s for n in (2, 1) for s in shaped_week(self.FIRST - n * WEEK, 80)]
        samples += [(self.FIRST - WEEK + h * 3600, level_at(h), self.FIRST) for h in range(1, 169)]
        return KnownPast(measured_weeks(samples, RESET), None)

    def test_candidates_and_the_beta_hint_count_a_forecast_beyond_the_limit_as_a_hit(self) -> None:
        history = self._history(lambda h: min(100.0, float(h)))     # at the limit from hour 100
        sink = benchmark._Sink()
        points = benchmark._score_measured_weeks(history, sink)
        self.assertEqual(sink.by_week("blend"), {str(self.FIRST): 0.0})
        self.assertEqual(points[0.5], [0.0])

    def test_the_first_day_counts_a_forecast_beyond_the_limit_as_a_hit(self) -> None:
        history = self._history(lambda h: min(100.0, float(h)))
        day = benchmark._first_day_by_hour([], history)
        self.assertEqual((day[-1]["e"], day[-1]["n"]), (0.0, 1))

    def test_cases_by_distance_count_a_forecast_beyond_the_limit_as_a_hit(self) -> None:
        history = self._history(lambda h: min(100.0, float(h)))
        week = history.measured[2]
        cases, _ = _cases_by_distance(week, 168, lambda s: history.levels(2, self.FIRST - WEEK, week.hourly, s))
        late = [c for c in cases if c.actual == 100.0]
        self.assertTrue(any(c.point > 100.0 for c in late))
        self.assertEqual({c.error for c in late if c.point >= 100.0}, {0.0})

    def test_a_forecast_from_an_hour_at_the_limit_counts_nowhere(self) -> None:
        history = self._history(lambda h: min(100.0, 10.0 * h))     # at the limit from hour 10
        day = benchmark._first_day_by_hour([], history)
        self.assertEqual([(e["n"], e["of"]) for e in day[8:10]], [(1, 1), (0, 0)])
        week = history.measured[2]
        cases, _ = _cases_by_distance(week, 168, lambda s: history.levels(2, self.FIRST - WEEK, week.hourly, s))
        self.assertEqual({c.day for c in cases}, {0})     # start hour 6, the only one with something used
        self.assertEqual(len(cases), len(range(12, 169, 6)))


class StoppedBelowLimitTests(unittest.TestCase):
    """A week in which usage counted double stopped at 50 points of the normal tariff."""

    FIRST = RESET - 3 * WEEK

    def _history(self) -> KnownPast:
        samples = [s for n in (2, 1) for s in shaped_week(self.FIRST - n * WEEK, 80)]
        samples += [(self.FIRST - WEEK + h * 3600, min(100.0, float(h)), self.FIRST) for h in range(1, 169)]
        twice = (metering.Period(self.FIRST - WEEK, self.FIRST, 2.0),)
        return KnownPast(metering.in_normal(measured_weeks(samples, RESET), None, twice), None)

    def test_a_forecast_beyond_the_stop_is_a_hit_in_candidates_hint_and_first_day(self) -> None:
        history = self._history()
        sink = benchmark._Sink()
        points = benchmark._score_measured_weeks(history, sink)
        self.assertEqual(sink.by_week("blend"), {str(self.FIRST): 0.0})
        self.assertEqual(points[0.5], [0.0])
        day = benchmark._first_day_by_hour([], history)
        self.assertEqual((day[-1]["e"], day[-1]["n"]), (0.0, 1))

    def test_cases_up_to_the_stop_count_their_error_and_later_ones_only_what_fell_short(self) -> None:
        history = self._history()
        week = history.measured[2]
        cases, _ = _cases_by_distance(week, 168, lambda s: history.levels(2, self.FIRST - WEEK, week.hourly, s))
        stopped = [c for c in cases if c.actual == 50.0]
        self.assertTrue(any(c.point > 50.0 for c in stopped))
        self.assertEqual({c.error for c in stopped if c.point >= 50.0}, {0.0})
        self.assertTrue(all(c.day * 24 < 100 for c in cases))     # no forecast from an hour after the stop


class CandidateLeakageTests(unittest.TestCase):
    """Every candidate's prediction for a case is blind to the target week after the start hour."""

    LAST_CUT = max(benchmark.CUTS)

    def _predictions(self, tail_scale: float):
        samples = []
        for n in range(5):
            reset = RESET - (4 - n) * WEEK
            start = reset - WEEK
            for t, u, r in shaped_week(reset, 60 + 10 * n, 1.0 + 0.1 * n):
                late = n == 3 and t > start + self.LAST_CUT * 3600
                samples.append((t, u * (tail_scale if late else 1.0), r))
        history = KnownPast(measured_weeks(samples, RESET), None)
        week = history.measured[3]
        start = week.resets_at - WEEK
        points = {}
        for h in benchmark.CUTS:
            past = history.levels(3, start, week.hourly, h)
            if not week.measured_at(h) or len(past) < MIN_WEEKS_STAGE2:
                continue
            for name, point in _case_predictions(history, 3, week.hourly[h], h, past).items():
                points[(name, h)] = point
        return points, week.end_value

    def test_no_candidate_sees_the_target_week_after_the_start_hour(self) -> None:
        plain, end_a = self._predictions(1.0)
        altered, end_b = self._predictions(1.5)
        self.assertNotAlmostEqual(end_a, end_b)
        self.assertEqual({name for name, _ in plain}, set(CANDIDATES))
        self.assertEqual(set(plain), set(altered))
        for key in plain:
            with self.subTest(candidate=key[0], hour=key[1]):
                self.assertAlmostEqual(plain[key], altered[key], places=9)


def _mid_week_forecast():
    from tokentempo.forecast import forecast_week
    from tokentempo.model import Window
    samples = shaped_week(RESET - 2 * WEEK, 60) + shaped_week(RESET - WEEK, 100)
    now = RESET - WEEK + 84 * 3600
    return forecast_week(Window("seven_day", 20.0, RESET), samples + [(now, 20.0, RESET)], now)


class CoverageTests(unittest.TestCase):
    @staticmethod
    def case(window: int, day: int, error: float, actual: float = 50.0, distance: int = 1) -> Case:
        return Case(window, day, distance, error, 50.0, actual, None)

    def test_errors_from_a_start_day_on_do_not_move_its_coverage(self) -> None:
        # table at distance 1 is 8 % of 50 = 4 points, so the edge is 54; 55 misses
        base = [self.case(1, 0, 3.0, actual=55.0), self.case(1, 1, 3.0), self.case(1, 2, 3.0)]
        changed = [base[0]] + [c._replace(error=40.0) for c in base[1:]]
        self.assertEqual(case_hits(base)[(1, 0)], [0])
        self.assertEqual(case_hits(changed)[(1, 0)], [0])
        # the same error on the first start day does not change its own coverage either
        self.assertEqual(case_hits([base[0]._replace(error=40.0)] + base[1:])[(1, 0)], [0])

    def test_earlier_start_days_widen_the_band(self) -> None:
        earlier = [self.case(1, 0, 40.0), self.case(1, 1, 3.0, actual=60.0)]
        # one earlier start day with error 40: (1 * 40 + 7 * 4) / 8 = 8.5, edge 58.5, so 60 still misses
        self.assertEqual(case_hits(earlier)[(1, 1)], [0])
        earlier = [self.case(1, 0, 40.0), self.case(1, 1, 3.0, actual=58.0)]
        self.assertEqual(case_hits(earlier)[(1, 1)], [1])

    def test_the_edge_is_the_one_forecast_week_draws(self) -> None:
        from tokentempo.forecast import error_for_day, mix_error, upper_edge
        fc = _mid_week_forecast()
        share_value = fc.used / (fc.target_now / 100)
        now_h = 84.0
        self.assertAlmostEqual(fc.high, upper_edge(fc.point, share_value, error_for_day(None, now_h, fc.point)))
        # the bench uses the same edge: a case lands exactly on it, with the table error and with a measured one
        distance = 4
        point = fc.point
        table_edge = upper_edge(point, share_value, mix_error(distance, point, None))
        at = Case(1, 0, distance, 3.0, point, table_edge, share_value)
        self.assertEqual(case_hits([at])[(1, 0)], [1])
        self.assertEqual(case_hits([at._replace(actual=table_edge + 0.01)])[(1, 0)], [0])
        earlier = Case(1, 0, distance, 30.0, point, 0.0, None)
        later = Case(1, 1, distance, 3.0, point, 0.0, share_value)
        measured_edge = upper_edge(point, share_value, mix_error(distance, point, (1, 30.0)))
        self.assertGreater(measured_edge, table_edge)
        self.assertEqual(case_hits([earlier, later._replace(actual=measured_edge)])[(1, 1)], [1])
        self.assertEqual(case_hits([earlier, later._replace(actual=measured_edge + 0.01)])[(1, 1)], [0])

    def test_share_value_lifts_the_edge_and_empty_days_are_none(self) -> None:
        high = self.case(1, 0, 3.0, actual=70.0)._replace(share_value=75.0)
        self.assertEqual(coverage_by_day([high]), [1.0, None, None, None, None, None, None])


class HintTests(unittest.TestCase):
    @staticmethod
    def errors(weeks: int, better: float) -> dict:
        return {0.5: [8.0] * weeks, 0.3: [8.5] * weeks, 0.4: [8.2] * weeks,
                0.6: [8.0 - better] * weeks, 0.7: [8.1] * weeks}

    def test_three_weeks_report_nothing(self) -> None:
        self.assertIsNone(_hint(self.errors(3, 3.0)))

    def test_four_weeks_and_a_better_beta_report_it(self) -> None:
        hint = _hint(self.errors(4, 3.0))
        self.assertEqual((hint["beta"], hint["weeks"]), (0.6, 4))
        self.assertAlmostEqual(hint["gain"], 3.0)

    def test_a_gain_of_two_points_or_less_is_no_hint(self) -> None:
        self.assertIsNone(_hint(self.errors(5, 2.0)))


class JumpTests(unittest.TestCase):
    @staticmethod
    def week(values, reset=RESET - WEEK):
        return [(reset - WEEK + (n + 1) * 3600, v, reset) for n, v in enumerate(values)]

    def test_jumps_of_two_points_or_more_count(self) -> None:
        result = jump_share(self.week([0, 1, 2, 5, 6]), RESET)
        self.assertEqual(result["total"], 0.5)
        self.assertEqual(result["by_week"], {str(RESET - WEEK): 0.5})

    def test_small_steps_and_the_reset_drop_do_not_count(self) -> None:
        samples = self.week([0, 1, 2, 3, 4]) + self.week([0, 1], reset=RESET)
        self.assertEqual(jump_share(samples, RESET + 1)["total"], 0.0)

    def test_the_running_week_is_left_out(self) -> None:
        self.assertEqual(jump_share(self.week([0, 5, 10], reset=RESET + WEEK), RESET)["by_week"], {})


class JumpPeriodTests(unittest.TestCase):
    """Four equal weeks of one point every four hours, four points at 08:00 each day, read in whole points."""

    FIRST = RESET - 4 * WEEK

    def _samples(self, rate) -> list:
        samples = []
        for n in range(4):
            used = 0.0
            for h in range(0, 168, 4):
                used += (4 if h % 24 == 8 else 1) * rate(n * 168 + h)
                samples.append((self.FIRST + n * WEEK + (h + 1) * 3600, float(int(used)),
                                self.FIRST + (n + 1) * WEEK))
        return samples

    def _half(self, from_h: int, to_h: int) -> tuple:
        return (metering.Period(self.FIRST + from_h * 3600, self.FIRST + to_h * 3600, 0.5),)

    def test_only_hours_in_the_normal_tariff_count(self) -> None:
        plain = jump_share(self._samples(lambda h: 1.0), RESET)
        promoted = jump_share(self._samples(lambda h: 0.5 if 2 * 168 <= h < 3 * 168 + 84 else 1.0), RESET,
                              self._half(2 * 168, 3 * 168 + 84))
        self.assertEqual((plain["total"], promoted["total"]), (0.444, 0.439))
        self.assertEqual(list(promoted["by_week"]),
                         [str(self.FIRST + n * WEEK) for n in (1, 2, 4)])

    def test_without_an_hour_in_the_normal_tariff_there_is_no_share(self) -> None:
        half = jump_share(self._samples(lambda h: 0.5), RESET, self._half(0, 4 * 168))
        self.assertEqual(half, {"total": None, "by_week": {}})

    def _share(self, readings: list, from_h: int, to_h: int):
        samples = [(self.FIRST + h * 3600, used, self.FIRST + WEEK) for h, used in readings]
        return jump_share(samples, RESET, self._half(from_h, to_h))["total"]

    def test_after_a_reset_only_the_rises_at_the_normal_rate_count(self) -> None:
        # 40 points inside the period, a reset to 0, then 42 or 30 points in one jump and 10 in single steps
        for jump in (42.0, 30.0):
            with self.subTest(jump=jump):
                inside = [(h, float(h)) for h in range(1, 41)]
                after = [(50, 0.0), (51, jump)] + [(51 + n, jump + n) for n in range(1, 11)]
                self.assertEqual(self._share(inside + after, 0, 45), round(jump / (jump + 10), 3))

    def test_a_reset_at_the_normal_rate_takes_nothing_from_the_usage(self) -> None:
        # rises of 1, 40, 6 and 1 around the drop from 41 to 0; the last reading lies inside the period
        readings = [(1, 1.0), (2, 41.0), (3, 0.0), (4, 6.0), (5, 7.0), (12, 9.0)]
        self.assertEqual(self._share(readings, 10, 20), round(46 / 48, 3))

    def test_a_week_without_a_period_is_measured_against_its_highest_reading(self) -> None:
        readings = [(h, float(h)) for h in range(1, 11)] + [(11, 0.0), (12, 5.0)]
        self.assertEqual(self._share(readings, 200, 210), 0.5)

    def test_a_rise_that_holds_an_hour_of_a_period_does_not_count(self) -> None:
        # the first reading holds every hour since the week began, 48 of them inside the period
        self.assertEqual(self._share([(60, 20.0), (61, 30.0), (62, 31.0)], 0, 48), round(10 / 11, 3))
        # nothing was read during the period, so the rise from 1 to 21 holds it whole
        self.assertEqual(self._share([(1, 1.0), (20, 21.0), (21, 24.0), (22, 25.0)], 5, 9), 0.6)

    def test_a_reading_on_the_hour_a_period_begins_or_ends_belongs_to_the_hour_before(self) -> None:
        # 1 + 3 points up to hour 4, 2 inside, 4 after it: seven of eight normal points came in jumps
        self.assertEqual(self._share([(1, 1.0), (4, 4.0), (8, 6.0), (12, 10.0)], 4, 8), 0.875)

    def test_fractions_inside_a_period_leave_no_usage(self) -> None:
        samples = [(self.FIRST + (n + 1) * 3600, 0.1 * (n + 1), self.FIRST + WEEK) for n in range(24)]
        self.assertEqual(jump_share(samples, RESET, self._half(0, 168)), {"total": None, "by_week": {}})

    def test_the_bench_passes_its_periods_on_and_the_table_shows_a_dash(self) -> None:
        result = run(self._samples(lambda h: 0.5), None, RESET, self._half(0, 4 * 168))
        self.assertIsNone(result["jump_share"]["total"])
        self.assertIn("upper estimate): -", format_table(result, Translator("en")))


class LabelTests(unittest.TestCase):
    def test_coverage_is_labelled_by_start_day_zero_to_six(self) -> None:
        from tokentempo.i18n import Translator
        data = run([(RESET - WEEK + 3600, 1.0, RESET)], fixture_log(), RESET - WEEK + 30 * 3600)
        data["coverage_by_day"] = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
        for lang in ("de", "en"):
            line = [l for l in benchmark.format_table(data, Translator(lang)).splitlines() if "10 %" in l][0]
            self.assertIn("Tag 0 10 %" if lang == "de" else "Day 0 10 %", line)
            self.assertIn("Tag 6 70 %" if lang == "de" else "Day 6 70 %", line)
            self.assertNotIn("7 70", line)


class FirstDayTests(unittest.TestCase):
    """The error per hour of the first day, from log weeks (and measured weeks when there are some)."""

    @staticmethod
    def steady_then_double() -> dict:
        """Four log weeks with 1 per hour, then one with 2 per hour; the running window follows."""
        values = [1.0] * 4 * 168 + [2.0] * 168
        return {"start_hour": FIRST_HOUR + 168, "values": values}

    def run_it(self) -> list:
        return run([(RESET - WEEK + 3600, 1.0, RESET)], self.steady_then_double(), RESET - WEEK + 30 * 3600)["first_day_by_hour"]

    def test_hours_one_to_twenty_four_are_listed_with_their_counts(self) -> None:
        rows = self.run_it()
        self.assertEqual([r["h"] for r in rows], list(range(1, 25)))
        self.assertEqual(json.loads(json.dumps(rows)), rows)

    def test_hour_one_has_a_rough_value_from_the_floor(self) -> None:
        row = self.run_it()[0]
        self.assertEqual((row["h"], row["n"], row["of"]), (1, 3, 3))
        self.assertGreater(row["e"], 20.0)   # rough, but there

    def test_a_known_week_gives_the_expected_error(self) -> None:
        row = self.run_it()[9]
        # weeks at 1 per hour hit exactly; the doubled week: 20 + 158 * sqrt(2) against 336
        doubled = abs(20 + 158 * 2 ** 0.5 - 336) / 336 * 100
        self.assertEqual((row["h"], row["n"], row["of"]), (10, 3, 3))
        self.assertAlmostEqual(row["e"], doubled / 3, places=2)

    def test_without_data_every_hour_is_empty(self) -> None:
        rows = run([], None, RESET)["first_day_by_hour"]
        self.assertEqual(len(rows), 24)
        self.assertTrue(all(r["e"] is None and r["n"] == 0 and r["of"] == 0 for r in rows))

    def test_a_tiny_typical_level_gives_the_blend_with_its_floor(self) -> None:
        # ends 10 and 1000, level 1 at hour 20: typical 1 is under 3 % of the mean end 505, the floor divides
        past = [[0.0] * 20 + [1.0] + [0.0] * 147 + [10.0], [0.0] * 20 + [1.0] + [0.0] * 147 + [1000.0]]
        self.assertIsNotNone(blend(2.0, past, 20))
        self.assertEqual(_first_day_value(2.0, past, 20), blend(2.0, past, 20))

    def test_the_share_value_never_stands_in_where_weeks_are_comparable(self) -> None:
        past = [[0.0] * 20 + [1.0] + [0.0] * 147 + [10.0], [0.0] * 20 + [1.0] + [0.0] * 147 + [1000.0]]
        self.assertIsNone(_first_day_value(0.0, past, 20))   # nothing used: no value, not a share value of 0

    def test_without_comparable_weeks_there_is_no_value(self) -> None:
        past = [[0.0] * 169] * 2
        self.assertIsNone(_first_day_value(1.0, past, 20))

    def test_the_table_shows_the_block_with_hour_error_and_weeks(self) -> None:
        data = run([(RESET - WEEK + 3600, 1.0, RESET)], self.steady_then_double(), RESET - WEEK + 30 * 3600)
        text = format_table(data, Translator("de"))
        self.assertIn("Erster Tag", text)
        self.assertRegex(text, r"\b10 h ±\d+,\d % \(3/3\)")
        self.assertRegex(text, r"\b1 h ±\d+,\d % \(3/3\)")


class PeriodsFieldTests(unittest.TestCase):
    def test_the_result_names_the_periods_it_was_computed_with(self) -> None:
        half = metering.Period(3600, 7200, 0.5)
        self.assertEqual(run([], None, WEEK)["periods"], [])
        self.assertEqual(run([], None, WEEK, (half,))["periods"], [{"start": 3600, "end": 7200, "factor": 0.5}])


class CommandTests(TempHomeTestCase):
    def test_command_prints_json_and_a_table(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["benchmark", "--json"]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["bench_version"], BENCH_VERSION)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["benchmark"]), 0)
        self.assertIn("Mischung", out.getvalue() + "Mischung")  # language follows the machine
        self.assertNotIn("None", out.getvalue())


if __name__ == "__main__":
    unittest.main()
