from __future__ import annotations

import dataclasses
import unittest

from unittest import mock

from helpers import TempHomeTestCase, WEEK, shaped_week, synthetic_week
from tokentempo.forecast import (STATUS_EARLY, STATUS_EASE, STATUS_LIMITED, STATUS_ON_PACE, STATUS_ROOM,
                                   WeekHistory, blend, error_for_day, forecast_linear, forecast_week, pace_factor,
                                   status_for, typical_estimated, typical_level, week_levels,
                                   week_levels_sourced)
from tokentempo.forecast import MAX_BLEND_WEEKS, _interp, measured_weeks
from tokentempo.forecast import KnownPast, _backtest_errors, miss
from tokentempo import benchmark, forecast as forecast_module, forecasts, metering, paths
from tokentempo.jsonio import write_json_atomic
from tokentempo.model import Snapshot, Window

RESET = 1_800_000_000


class StatusTests(unittest.TestCase):
    def test_factor(self) -> None:
        self.assertAlmostEqual(pace_factor(40, 80), 1.5)    # 60 left, 40 expected
        self.assertAlmostEqual(pace_factor(60, 120), 2 / 3)
        self.assertEqual(pace_factor(50, 50), float("inf"))

    def test_thresholds(self) -> None:
        self.assertEqual(status_for(40, 80), STATUS_ROOM)       # factor 1.5
        self.assertEqual(status_for(50, 95), STATUS_ON_PACE)    # factor 1.11
        self.assertEqual(status_for(50, 100), STATUS_ON_PACE)   # factor 1.0
        self.assertEqual(status_for(50, 101), STATUS_EASE)
        self.assertEqual(status_for(100, 120), STATUS_LIMITED)

    def test_five_hour_window_waits_for_its_early_share(self) -> None:
        reset = 1_000_000.0
        early = forecast_linear(Window("five_hour", 2.0, reset), now=reset - 5 * 3600 + 600)  # 3 % elapsed
        self.assertEqual(early.status, STATUS_EARLY)
        limited = forecast_linear(Window("five_hour", 100.0, reset), now=reset - 5 * 3600 + 600)
        self.assertEqual(limited.status, STATUS_LIMITED)
        later = forecast_linear(Window("five_hour", 2.0, reset), now=reset - 4 * 3600)  # 20 % elapsed
        self.assertNotEqual(later.status, STATUS_EARLY)


class WeekForecastTests(unittest.TestCase):
    def test_linear_without_history(self) -> None:
        now = RESET - WEEK / 2
        fc = forecast_week(Window("seven_day", 40.0, RESET), [], now)
        self.assertEqual(fc.stage, 1)
        self.assertAlmostEqual(fc.point, 80.0, places=1)
        self.assertEqual(fc.status, STATUS_ROOM)
        self.assertAlmostEqual(fc.target_now, 50, places=1)  # even pace without history

    def test_profile_forecast_learns_quiet_weekend(self) -> None:
        history = []
        for k, end in enumerate([70, 75, 72, 68], start=1):
            history += synthetic_week(RESET - k * WEEK, end)
        now = RESET - WEEK + 76 * 3600  # Thursday 13:00
        current = synthetic_week(RESET, 72, until=int(now))
        used = current[-1][1]
        fc = forecast_week(Window("seven_day", used, RESET), history + current, now)
        self.assertEqual(fc.weeks_of_history, 4)
        self.assertAlmostEqual(fc.point, 72, delta=6)
        self.assertGreater(fc.confidence, 0.5)
        self.assertLessEqual(fc.low, fc.point)
        self.assertGreaterEqual(fc.high, fc.point)
        # The fair-pace marker follows the learned rhythm (busy weekdays come first).
        self.assertGreater(fc.target_now, fc.elapsed + 10)
        self.assertEqual(len(fc.fair_curve), 169)
        # Linear extrapolation would overestimate because the weekend is quiet.
        linear = forecast_week(Window("seven_day", used, RESET), [], now)
        self.assertGreater(linear.point, fc.point + 10)

    def test_improves_continuously_with_each_week(self) -> None:
        now = RESET - WEEK + 76 * 3600
        current = synthetic_week(RESET, 72, until=int(now))
        used = current[-1][1]
        errors, confidences, history = [], [], []
        for k in range(1, 6):
            history += synthetic_week(RESET - k * WEEK, 72)
            fc = forecast_week(Window("seven_day", used, RESET), history + current, now)
            errors.append(abs(fc.point - 72))
            confidences.append(fc.confidence)
        self.assertEqual(errors, sorted(errors, reverse=True))  # error shrinks step by step
        self.assertEqual(confidences, sorted(confidences))       # confidence grows step by step

    def test_cold_start_from_session_logs(self) -> None:
        from helpers import weekday_profile
        now = RESET - WEEK + 76 * 3600
        start = RESET - WEEK
        first_hour = (start - 4 * WEEK) // 3600
        values = []
        for _ in range(4):
            values += [weekday_profile(h) * 1000 for h in range(168)]
        log_hours = {"start_hour": first_hour, "values": values}
        current = synthetic_week(RESET, 72, until=int(now))
        used = current[-1][1]
        without = forecast_week(Window("seven_day", used, RESET), current, now)
        with_logs = forecast_week(Window("seven_day", used, RESET), current, now, log_hours)
        self.assertEqual(with_logs.log_weeks, 4)
        self.assertLess(abs(with_logs.point - 72), abs(without.point - 72))
        self.assertGreater(with_logs.confidence, 0)
        self.assertEqual(without.confidence, 0)

    def test_reconstructs_start_when_tracking_begins_mid_week(self) -> None:
        start = RESET - WEEK
        now = start + 82 * 3600
        samples = [(start + 81 * 3600, 44.0, RESET), (now, 44.0, RESET)]
        values = [1.0 if (h % 24) in range(9, 18) else 0.0 for h in range(82)]
        log_hours = {"start_hour": start // 3600, "values": values}
        for logs in (None, log_hours):
            fc = forecast_week(Window("seven_day", 44.0, RESET), samples, now, logs)
            hourly = fc.current_hourly
            self.assertAlmostEqual(fc.reconstructed_until, 81.0)
            self.assertAlmostEqual(fc.reconstructed_value, 44.0)
            self.assertEqual(hourly[0], 0.0)
            self.assertGreater(hourly[60], 20.0)        # no flat zero line before the first sample
            self.assertTrue(all(b >= a for a, b in zip(hourly, hourly[1:])))
            self.assertLess(fc.pace_24h, 30.0)          # not the full 44 points in one day
            self.assertTrue(fc.pace_24h_estimated)
        # Session-log activity shapes the estimate: nights stay flat.
        fc = forecast_week(Window("seven_day", 44.0, RESET), samples, now, log_hours)
        self.assertAlmostEqual(fc.current_hourly[2], fc.current_hourly[5])

    def test_estimates_past_weeks_only_until_real_weeks_exist(self) -> None:
        start = RESET - WEEK
        now = start + 82 * 3600
        first_hour = start // 3600 - 3 * 168
        values = [1.0] * 168 + [1.0] * 168 + [2.0] * 168 + [2.0] * 82   # last week twice as busy as before
        log_hours = {"start_hour": first_hour, "values": values}
        samples = [(start + 3600, 0.0, RESET), (now, 41.0, RESET)]
        fc = forecast_week(Window("seven_day", 41.0, RESET), samples, now, log_hours)
        self.assertEqual(len(fc.estimated_weeks), 3)
        by_reset = dict(fc.estimated_weeks)
        self.assertAlmostEqual(by_reset[start], 2 * by_reset[start - WEEK], delta=0.5)
        self.assertGreater(by_reset[start], 60)        # 41 % for 82 h of activity -> ~84 % per busy week
        # A really measured week replaces the estimate for that week.
        real = synthetic_week(start, 70)
        fc = forecast_week(Window("seven_day", 41.0, RESET), real + samples, now, log_hours)
        self.assertNotIn(start, dict(fc.estimated_weeks))
        self.assertEqual(len(fc.estimated_weeks), 2)

    def test_estimated_weeks_stay_put_when_the_current_week_measures_more(self) -> None:
        start = RESET - WEEK
        first_hour = start // 3600 - 3 * 168
        log_hours = {"start_hour": first_hour, "values": [1.0] * (3 * 168 + 120)}
        real = synthetic_week(start - WEEK, 70)
        before = [(start + 3600, 0.0, RESET), (start + 50 * 3600, 20.0, RESET)]
        after = before + [(start + 100 * 3600, 90.0, RESET)]
        a = forecast_week(Window("seven_day", 20.0, RESET), real + before, start + 50 * 3600, log_hours)
        b = forecast_week(Window("seven_day", 90.0, RESET), real + after, start + 100 * 3600, log_hours)
        self.assertEqual(len(a.estimated_weeks), 2)
        self.assertEqual(a.estimated_weeks, b.estimated_weeks)
        self.assertEqual(a.k, b.k)
        self.assertAlmostEqual(a.k, 70 / 168, places=3)

    def test_late_started_week_keeps_its_last_sample_as_end_value(self) -> None:
        start = RESET - WEEK
        log_hours = {"start_hour": start // 3600 - 3 * 168, "values": [1.0] * (3 * 168 + 82)}
        late = [(start - 4 * 86400, 43.0, start), (start - 2 * 86400, 70.0, start)]
        now = start + 82 * 3600
        samples = late + [(start + 3600, 0.0, RESET), (now, 41.0, RESET)]
        fc = forecast_week(Window("seven_day", 41.0, RESET), samples, now, log_hours)
        self.assertIn((start, 70.0), fc.past_weeks)      # no limit on how far the last sample sits from the reset
        self.assertNotIn(start, dict(fc.estimated_weeks))
        self.assertEqual(fc.weeks_of_history, 0)         # only fully observed weeks are counted
        self.assertEqual(fc.past_weeks, sorted(fc.past_weeks))

    def test_week_without_any_sample_stays_estimated(self) -> None:
        start = RESET - WEEK
        log_hours = {"start_hour": start // 3600 - 3 * 168, "values": [1.0] * (3 * 168 + 82)}
        late = [(start - 4 * 86400, 43.0, start), (start - 2 * 86400, 70.0, start)]
        now = start + 82 * 3600
        samples = late + [(start + 3600, 0.0, RESET), (now, 41.0, RESET)]
        fc = forecast_week(Window("seven_day", 41.0, RESET), samples, now, log_hours)
        self.assertEqual(sorted(dict(fc.estimated_weeks)), [start - 2 * WEEK, start - WEEK])
        self.assertEqual([r for r, _ in fc.past_weeks], [start])

    def _late_week_forecast(self, samples, log_hours=None):
        now = RESET - WEEK + 76 * 3600
        full = synthetic_week(RESET - 2 * WEEK, 70)
        return forecast_week(Window("seven_day", 30.0, RESET), full + samples, now, log_hours)

    def test_late_started_week_shapes_the_profile_only_where_measured(self) -> None:
        week = RESET - WEEK
        first = week - WEEK + 100 * 3600
        late = [(first, 20.0, week), (first + 50 * 3600, 30.0, week), (week - 3600, 100.0, week)]
        base = self._late_week_forecast([]).fair_curve
        mixed = self._late_week_forecast(late).fair_curve
        self.assertEqual(mixed[:100], base[:100])         # nothing measured before the first sample, no logs
        self.assertNotAlmostEqual(mixed[150][1], base[150][1], places=1)

    def test_late_started_week_uses_its_log_curve_before_the_first_sample(self) -> None:
        week = RESET - WEEK
        week_start = week - WEEK
        first = week_start + 100 * 3600
        late = [(first, 50.0, week), (week_start + 130 * 3600, 70.0, week), (week - 3600, 100.0, week)]
        values = [1.0] * 100 + [0.0] * 68                # log activity of that week only, all in the first 100 hours
        log_hours = {"start_hour": week_start // 3600, "values": values}
        curve = dict(self._late_week_forecast(late, log_hours).fair_curve)
        base = dict(self._late_week_forecast([]).fair_curve)
        full_share = 2 * base[24.0] / 100 - 24 / 168             # base profile is the mean of prior and the full week
        self.assertAlmostEqual(curve[24.0], 100 * (24 / 168 + full_share + 0.5 * 0.24) / 2.5, places=3)
        # From the first sample on only the measurement counts, not the log curve of that week.
        no_logs = dict(self._late_week_forecast(late).fair_curve)
        self.assertAlmostEqual(curve[130.0], no_logs[130.0], places=3)

    def test_profile_is_monotone_and_ends_at_one_with_mixed_weeks(self) -> None:
        week = RESET - WEEK
        first = week - WEEK + 100 * 3600
        late = [(first, 12.0, week), (week - 3 * 3600, 100.0, week)]   # back-loaded, unlike the full week
        fc = self._late_week_forecast(late)
        values = [v for _, v in fc.fair_curve]
        self.assertTrue(all(b >= a for a, b in zip(values, values[1:])))
        self.assertAlmostEqual(values[-1], 100.0)

    def test_partial_week_counts_less_than_full_week(self) -> None:
        week = RESET - WEEK
        now = RESET - WEEK + 76 * 3600
        partial = [(week - WEEK + 120 * 3600, 50.0, week), (week - 3600, 100.0, week)]
        part = forecast_week(Window("seven_day", 30.0, RESET), partial, now)
        full = forecast_week(Window("seven_day", 30.0, RESET), synthetic_week(week, 100), now)
        self.assertGreater(part.confidence, 0)
        self.assertLess(part.confidence, full.confidence)
        self.assertAlmostEqual(part.confidence, (49 / 169) / (49 / 169 + 2), places=3)

    def test_measured_days_counts_hours_from_the_first_measured_hour(self) -> None:
        week = RESET - WEEK
        now = RESET - WEEK + 76 * 3600
        full = synthetic_week(RESET - 2 * WEEK, 70)
        fc = forecast_week(Window("seven_day", 30.0, RESET), full, now)
        self.assertEqual(fc.measured_days, 7.0)
        partial = [(week - WEEK + 120 * 3600, 50.0, week), (week - 3600, 100.0, week)]
        fc = forecast_week(Window("seven_day", 30.0, RESET), full + partial, now)
        self.assertEqual(fc.measured_days, 9.0)          # 7.0 full + 48 h = 2.0

    def test_measured_days_ignores_the_running_week_and_is_zero_without_history(self) -> None:
        now = RESET - WEEK + 76 * 3600
        fc = forecast_week(Window("seven_day", 30.0, RESET), [(now - 3600, 28.0, RESET), (now, 30.0, RESET)], now)
        self.assertEqual(fc.measured_days, 0.0)
        self.assertEqual(forecast_linear(Window("five_hour", 22.0, RESET)).measured_days, 0.0)

    def test_no_reconstruction_when_tracked_from_start(self) -> None:
        now = RESET - WEEK / 2
        samples = [(RESET - WEEK + 600, 0.0, RESET)] + synthetic_week(RESET, 72, until=int(now))
        fc = forecast_week(Window("seven_day", samples[-1][1], RESET), samples, now)
        self.assertEqual(fc.reconstructed_until, 0.0)
        self.assertFalse(fc.pace_24h_estimated)

    def test_stage3_with_backtest(self) -> None:
        history = []
        for k, end in enumerate([70, 75, 72, 68, 80, 66, 71], start=1):
            history += synthetic_week(RESET - k * WEEK, end)
        now = RESET - WEEK / 2
        fc = forecast_week(Window("seven_day", 45.0, RESET), history, now)
        self.assertEqual(fc.stage, 3)
        self.assertIsNotNone(fc.accuracy)

    def test_limit_time_when_over(self) -> None:
        now = RESET - WEEK / 2
        fc = forecast_week(Window("seven_day", 70.0, RESET), [], now)
        self.assertEqual(fc.status, STATUS_EASE)
        self.assertLess(fc.factor, 1)
        self.assertIsNotNone(fc.limit_at)
        self.assertLess(fc.limit_at, RESET)

    def _tail_week(self, resets_at, from_h, mid_value=None, end=100.0):
        """A week measured only from hour `from_h` on (and at hour 84 if `mid_value` is given)."""
        start = resets_at - WEEK
        samples = [(start + from_h * 3600, 20.0, resets_at)]
        if mid_value is not None:
            samples.append((start + 84 * 3600, mid_value, resets_at))
        samples.append((resets_at - 3600, end, resets_at))
        return samples

    def _history(self, from_h, mids=(25.0, 50.0, 100.0)):
        history = []
        for k, mid in enumerate(mids, start=1):
            history += self._tail_week(RESET - k * WEEK, from_h, mid if from_h < 84 else None)
        return history

    def test_typical_now_is_the_level_the_blend_scales_by(self) -> None:
        now = RESET - WEEK / 2
        window = Window("seven_day", 45.0, RESET)
        for from_h in (60, 100):  # the second week only started measuring after this hour: estimated level
            with self.subTest(from_h=from_h):
                history = self._history(from_h, (40.0, 60.0))
                fc = forecast_week(window, history, now)
                measured = measured_weeks([s for s in history if s[2] < RESET - 1], now)
                levels = [w for _, w in week_levels(measured, None, None, RESET - WEEK)]
                expected = typical_level(levels, (now - (RESET - WEEK)) / 3600)
                self.assertIsNotNone(expected)
                self.assertAlmostEqual(fc.typical_now, expected, places=6)
                self.assertAlmostEqual(fc.typical_now, sum(_interp(w, 84) for w in levels) / len(levels), places=6)

    def test_typical_weeks_counts_the_weeks_behind_typical_now(self) -> None:
        now = RESET - WEEK / 2
        window = Window("seven_day", 45.0, RESET)
        for mids in ((40.0, 60.0), (25.0, 50.0, 100.0), (30.0,) * (MAX_BLEND_WEEKS + 2)):
            with self.subTest(weeks=len(mids)):
                fc = forecast_week(window, self._history(0, mids), now)
                self.assertEqual(fc.typical_weeks, min(len(mids), MAX_BLEND_WEEKS))
        self.assertIsNone(forecast_week(window, [], now).typical_weeks)

    def test_typical_now_is_marked_estimated_only_when_a_week_did_not_measure_this_hour(self) -> None:
        now = RESET - WEEK / 2
        window = Window("seven_day", 45.0, RESET)
        measured = forecast_week(window, self._history(0, (40.0, 60.0)), now)
        self.assertIsNotNone(measured.typical_now)
        self.assertFalse(measured.typical_now_estimated)
        late = forecast_week(window, self._history(100, (40.0, 60.0)), now)
        self.assertTrue(late.typical_now_estimated)
        self.assertFalse(forecast_week(window, [], now).typical_now_estimated)

    def test_typical_now_is_none_without_earlier_weeks(self) -> None:
        now = RESET - WEEK / 2
        self.assertIsNone(forecast_week(Window("seven_day", 45.0, RESET), [], now).typical_now)
        self.assertIsNone(typical_level([], 84.0))

    def test_band_width_does_not_depend_on_how_much_the_past_weeks_spread(self) -> None:
        now = RESET - WEEK / 2
        window = Window("seven_day", 45.0, RESET)
        for from_h in (60, 100):
            with self.subTest(from_h=from_h):
                fc = forecast_week(window, self._history(from_h), now)
                width = max(2.0, 0.09 * fc.point)
                self.assertAlmostEqual(fc.low, max(45.0, fc.point - width), places=6)
                self.assertGreaterEqual(fc.high, fc.point + width - 1e-6)

    def test_backtest_checks_late_started_weeks_only_at_hours_they_measured(self) -> None:
        now = RESET - WEEK / 2
        window = Window("seven_day", 45.0, RESET)
        full = synthetic_week(RESET - 4 * WEEK, 70) + synthetic_week(RESET - 5 * WEEK, 75)
        mids = (25.0, 50.0, 90.0)     # a week at the limit by mid-week would not be checked
        counted = forecast_week(window, full + self._history(60, mids), now)
        self.assertIsNotNone(counted.accuracy)
        self.assertEqual(counted.stage, 3)
        skipped = forecast_week(window, full + self._history(100, mids), now)
        self.assertIsNone(skipped.accuracy)
        self.assertEqual(skipped.stage, 2)

    def test_partial_first_week_is_ignored(self) -> None:
        start = RESET - 2 * WEEK
        partial = [(start + 4 * 86400, 50.0, RESET - WEEK)]
        fc = forecast_week(Window("seven_day", 30.0, RESET), partial, RESET - WEEK / 2)
        self.assertEqual(fc.weeks_of_history, 0)


def _log(first_week_reset: int, weeks: int, per_hour) -> dict:
    """Session-log activity covering `weeks` windows that end at first_week_reset, +WEEK, ..."""
    start_hour = (first_week_reset - WEEK) // 3600
    return {"start_hour": start_hour, "values": [per_hour(h) for h in range(weeks * 168)]}


def _measured(resets_at: int, per_hour: float, first_idx: int = 0, dip_at: int = 0) -> WeekHistory:
    hourly = [0.0 if h < first_idx else 10.0 + per_hour * (h - first_idx) for h in range(169)]
    if first_idx == 0:
        hourly = [per_hour * h for h in range(169)]
    if dip_at:
        hourly[dip_at] -= 1.0   # an idle session reports the old value for one hour
    return WeekHistory(resets_at, hourly, first_idx)


class CalibrationTests(unittest.TestCase):
    PAST = RESET - 3 * WEEK

    def test_k_is_percent_gained_per_log_activity_of_measured_hours(self) -> None:
        log = _log(self.PAST, 2, lambda h: 2.0)
        weeks = [_measured(self.PAST, 0.5), _measured(self.PAST + WEEK, 0.25)]
        # 84 % + 42 % gained over 2 * 336 units of activity
        self.assertAlmostEqual(KnownPast(weeks, log).k_now(None), 126.0 / 672, places=3)

    def test_dip_and_recovery_do_not_change_k(self) -> None:
        log = _log(self.PAST, 1, lambda h: 1.0)
        plain = KnownPast([_measured(self.PAST, 0.25)], log).k_now(None)
        dipped = KnownPast([_measured(self.PAST, 0.25, dip_at=50)], log).k_now(None)
        self.assertAlmostEqual(plain, 0.25, places=3)
        self.assertAlmostEqual(dipped, plain, places=3)

    def test_late_started_week_counts_only_from_its_first_measured_hour(self) -> None:
        # Activity is 1/h before hour 100 and 4/h after; the first measured value (10) is not a gain.
        log = _log(self.PAST, 1, lambda h: 1.0 if h < 100 else 4.0)
        late = _measured(self.PAST, 0.5, first_idx=100)
        self.assertAlmostEqual(KnownPast([late], log).k_now(None), 0.5 * 68 / (4.0 * 68), places=3)

    def test_no_k_without_measured_hours_with_log_activity(self) -> None:
        self.assertIsNone(KnownPast([], _log(self.PAST, 1, lambda h: 1.0)).k_now(None))
        self.assertIsNone(KnownPast([_measured(self.PAST, 0.25)], _log(self.PAST, 1, lambda h: 0.0)).k_now(None))
        self.assertIsNone(KnownPast([_measured(self.PAST, 0.25)], None).k_now(None))
        # logs exist, but only for a week with no measured hour
        self.assertIsNone(KnownPast([_measured(self.PAST, 0.25)], _log(self.PAST + WEEK, 1, lambda h: 1.0)).k_now(None))

    def test_cold_start_uses_the_current_week_only_without_a_measured_week(self) -> None:
        start = RESET - WEEK
        log = _log(RESET - 3 * WEEK, 4, lambda h: 1.0)
        current = [0.5 * h for h in range(49)]
        self.assertAlmostEqual(KnownPast([], log).k_now((start, current, 48.0)), 0.5, places=3)
        # with a finished measured week the current week no longer matters
        weeks = [_measured(RESET - 2 * WEEK, 0.25)]
        self.assertAlmostEqual(KnownPast(weeks, log).k_now((start, current, 48.0)), 0.25, places=3)
        # too little used or too few hours: no calibration
        self.assertIsNone(KnownPast([], log).k_now((start, [0.01 * h for h in range(49)], 48.0)))
        self.assertIsNone(KnownPast([], log).k_now((start, current[:11], 10.0)))


def _readings(resets_at: int, level_at) -> list:
    """Hourly samples of a finished window reading `level_at(hour)` percent."""
    start = resets_at - WEEK
    return [(start + h * 3600, level_at(h), resets_at) for h in range(1, 169)]


class WeekLevelsTests(unittest.TestCase):
    PAST = RESET - 3 * WEEK

    def test_the_stop_is_the_first_hour_from_which_the_week_stayed_at_the_limit(self) -> None:
        def level(h: int) -> float:
            if h < 80:
                return min(100.0, 2.0 * h)                  # 100 from hour 50, reset at hour 80
            return min(100.0, 2.0 * (h - 80))               # 100 again from hour 130
        week = measured_weeks(_readings(self.PAST, level), RESET)[0]
        self.assertEqual(week.stop_idx, 130)

    def test_a_week_reset_after_the_limit_that_never_returned_is_not_stopped(self) -> None:
        samples = _readings(self.PAST, lambda h: min(100.0, 2.0 * h) if h < 80 else 0.0)
        week = measured_weeks(samples, RESET)[0]
        self.assertIsNone(week.stop_idx)
        self.assertEqual(week_levels([week], None, None, RESET - WEEK)[0][1], week.hourly)

    # One point per hour, at the limit from hour 100; beside it an even week that ends at 84 %.
    def _stopped_beside(self, *others) -> list:
        stopped = _readings(self.PAST + WEEK, lambda h: min(100.0, float(h)))
        samples = stopped + [s for n, per_hour in enumerate(others) for s in
                             _readings(self.PAST - n * WEEK, lambda h, p=per_hour: p * h)]
        return measured_weeks(samples, RESET)

    def test_a_stopped_week_goes_on_like_a_forecast_made_at_the_stop(self) -> None:
        for others, at_134, end in (((0.5,), 124.0, 148.1), ((), 126.2, 152.5)):
            with self.subTest(others=others):
                weeks = self._stopped_beside(*others)
                levels = dict(week_levels(weeks, None, None, RESET - WEEK))[self.PAST + WEEK]
                self.assertEqual(levels[:101], weeks[-1].hourly[:101])
                self.assertAlmostEqual(levels[134], at_134, delta=0.05)
                self.assertAlmostEqual(levels[168], end, delta=0.05)

    def test_only_the_last_free_weeks_show_how_a_stopped_week_would_have_gone_on(self) -> None:
        def forecast_after(older_end: float):
            free = [older_end] * 15 + [40.0] * 5 + [90.0 if n % 2 else None for n in range(10)]
            samples = []
            for n, end in enumerate(free):
                resets_at = RESET - (len(free) - n) * WEEK
                samples += (_readings(resets_at, lambda h: min(100.0, float(h))) if end is None
                            else shaped_week(resets_at, end))
            now = RESET - WEEK + 84 * 3600
            levels = week_levels(measured_weeks(samples, now), None, None, RESET - WEEK)
            fc = forecast_week(Window("seven_day", 45.0, RESET), samples + [(now, 45.0, RESET)], now)
            stopped_end = levels[-2][1][-1]     # every other week of the last ten, the newest one free
            return stopped_end, fc.point

        for older_end in (40.0, 5.0):
            with self.subTest(older_end=older_end):
                stopped_end, point = forecast_after(older_end)
                self.assertAlmostEqual(stopped_end, 142.3, delta=0.05)
                self.assertAlmostEqual(point, 88.1, delta=0.05)

    def test_a_week_that_ends_at_zero_says_nothing_about_the_rest(self) -> None:
        emptied = measured_weeks(_readings(self.PAST - WEEK, lambda h: 30.0 if h < 100 else 0.0), RESET)
        levels = dict(week_levels(emptied + self._stopped_beside(0.5), None, None, RESET - WEEK))
        self.assertAlmostEqual(levels[self.PAST + WEEK][168], 148.1, delta=0.05)

    def test_a_week_known_only_from_the_log_shows_how_a_stopped_week_would_have_gone_on(self) -> None:
        sourced = week_levels_sourced(self._stopped_beside(), _log(self.PAST, 1, lambda h: 1.0), 0.5, RESET - WEEK)
        self.assertEqual([entry[2] for entry in sourced], [169, 0])
        self.assertAlmostEqual(sourced[-1][1][168], 148.1, delta=0.05)

    def test_an_early_limit_does_not_tip_a_quiet_week(self) -> None:
        def quiet(h: int) -> float:
            return 2.0 * h / 24 if h <= 24 else 2.0 + 58.0 * (h - 24) / 144
        samples = [s for n in (4, 3, 2) for s in _readings(RESET - n * WEEK, quiet)]
        samples += _readings(RESET - WEEK, lambda h: min(100.0, 5.0 * h))
        now = RESET - WEEK + 12 * 3600
        fc = forecast_week(Window("seven_day", 1.0, RESET), samples + [(now, 1.0, RESET)], now)
        self.assertLess(fc.point, 50.0)
        self.assertEqual(fc.status, STATUS_ROOM)

    def test_the_limit_leaves_end_values_of_past_weeks_and_marks_later_hours_as_estimated(self) -> None:
        samples = _readings(self.PAST + WEEK, lambda h: min(100.0, float(h)))
        samples += _readings(self.PAST, lambda h: 0.5 * h)
        log = _log(self.PAST, 2, lambda h: 1.0)
        for hour, estimated in ((100, False), (101, True)):
            with self.subTest(hour=hour):
                now = RESET - WEEK + hour * 3600
                fc = forecast_week(Window("seven_day", 10.0, RESET), samples + [(now, 10.0, RESET)], now)
                self.assertEqual(fc.typical_now_estimated, estimated)
                self.assertEqual(fc.past_weeks, [(self.PAST, 84.0), (self.PAST + WEEK, 100.0)])
        # 100 % came in the first 100 units of activity; counting the hours after the stop would give 0.595
        self.assertAlmostEqual(KnownPast(self._stopped_beside(), log).k_now(None), 1.0, places=3)

    def test_measured_hours_keep_their_value_and_unmeasured_weeks_follow_the_log(self) -> None:
        log = _log(self.PAST, 3, lambda h: 1.0)
        measured = [_measured(self.PAST + WEEK, 0.25)]
        levels = dict(week_levels(measured, log, 0.5, RESET - WEEK))
        self.assertEqual(levels[self.PAST + WEEK], measured[0].hourly)
        estimated = levels[self.PAST]
        self.assertEqual(len(estimated), 169)
        self.assertAlmostEqual(estimated[168], 84.0, places=3)   # 168 units of activity times k
        self.assertAlmostEqual(estimated[84], 42.0, places=3)

    def test_without_k_only_measured_weeks(self) -> None:
        log = _log(self.PAST, 3, lambda h: 1.0)
        measured = [_measured(self.PAST + WEEK, 0.25)]
        self.assertEqual([r for r, _ in week_levels(measured, log, None, RESET - WEEK)], [self.PAST + WEEK])

    def test_sources_tell_which_hours_are_measured(self) -> None:
        log = _log(self.PAST, 3, lambda h: 1.0)
        measured = [_measured(self.PAST + WEEK, 0.25), _measured(self.PAST + 2 * WEEK, 0.5, first_idx=100)]
        sourced = week_levels_sourced(measured, log, 0.5, RESET - WEEK)
        by_week = {resets_at: known_from for resets_at, _, known_from, _ in sourced}
        self.assertEqual({entry[3] for entry in sourced}, {168})      # no week here stood at the limit
        self.assertEqual(by_week[self.PAST + WEEK], 0)
        self.assertEqual(by_week[self.PAST + 2 * WEEK], 100)
        self.assertEqual(by_week[self.PAST], 169)   # only from the session log
        self.assertFalse(typical_estimated(sourced[1:2], 84.0))
        self.assertTrue(typical_estimated(sourced, 84.0))
        self.assertFalse(typical_estimated([(1, [0.0], 100, 168)], 100.0))
        self.assertTrue(typical_estimated([(1, [0.0], 100, 168)], 99.0))

    def test_hours_before_the_first_measurement_follow_the_log_share(self) -> None:
        # Activity is 1/h up to hour 50, then nothing until hour 100: share at 50 is half of that at 100.
        log = _log(self.PAST, 1, lambda h: 1.0 if h < 50 else (0.0 if h < 100 else 1.0))
        late = _measured(self.PAST, 0.5, first_idx=100)
        levels = dict(week_levels([late], log, 0.5, RESET - WEEK))[self.PAST]
        self.assertAlmostEqual(levels[100], 10.0, places=3)
        self.assertAlmostEqual(levels[50], 10.0, places=3)     # all activity before 100 happened by hour 50
        self.assertAlmostEqual(levels[25], 5.0, places=3)
        self.assertAlmostEqual(levels[110], late.hourly[110], places=3)

    def test_hours_before_the_first_measurement_follow_the_profile_without_log_for_that_week(self) -> None:
        late = _measured(self.PAST, 0.5, first_idx=100)
        other_week = _log(self.PAST + WEEK, 1, lambda h: 1.0)     # log does not cover the measured week
        levels = dict(week_levels([late], other_week, 0.5, RESET - WEEK))[self.PAST]
        self.assertAlmostEqual(levels[100], 10.0, places=3)
        self.assertGreater(levels[50], 0.0)
        self.assertLess(levels[50], 10.0)
        self.assertTrue(all(b >= a - 1e-9 for a, b in zip(levels[:101], levels[1:101])))


def _mid_week(history_ends, used, log_hours=None, extra=()):
    """Forecast at hour 84 of a week after weeks of the given ends (oldest first)."""
    samples = []
    for n, end in enumerate(reversed(history_ends), start=1):
        samples += shaped_week(RESET - n * WEEK, end)
    now = RESET - WEEK + 84 * 3600
    samples += [(now, used, RESET)] + list(extra)
    return forecast_week(Window("seven_day", used, RESET), samples, now, log_hours)


def _half(from_h: int, to_h: int) -> tuple:
    """A period at half rate, in hours relative to the start of the window that resets at RESET."""
    start = RESET - WEEK
    return (metering.Period(start + from_h * 3600, start + to_h * 3600, 0.5),)


def _even_samples(periods: tuple, earlier: int, now_h: int) -> list:
    """`earlier` weeks and the running one up to hour `now_h`; every hour uses the same, 60 points a week."""
    samples = []
    for n in range(-earlier, 1):
        start = RESET - WEEK + n * WEEK
        level = 0.0
        for h in range(168 if n < 0 else now_h):
            level += 60.0 / 168 * metering.tariffs(periods, (start + h * 3600) // 3600, 1)[0]
            samples.append((start + (h + 1) * 3600, level, start + WEEK))
    return samples


def _even_history(periods: tuple, earlier: int, now_h: int, known: tuple = None):
    """Forecast after those weeks; `known` is the list the forecast gets (default the one behind the samples)."""
    samples = _even_samples(periods, earlier, now_h)
    return forecast_week(Window("seven_day", samples[-1][1], RESET), samples, RESET - WEEK + now_h * 3600,
                         None, None, periods if known is None else known)


class AnnouncedPeriodTests(unittest.TestCase):
    def test_periods_that_touch_no_week_leave_the_forecast_bit_identical(self) -> None:
        samples = []
        for n, end in enumerate((55, 70, 62), start=1):
            samples += synthetic_week(RESET - n * WEEK, end)
        now = RESET - WEEK + 76 * 3600
        samples += synthetic_week(RESET, 72, until=now)
        window = Window("seven_day", samples[-1][1], RESET)
        log = _log(RESET - 5 * WEEK, 6, lambda h: 1.0 + h % 7)
        plain = forecast_week(window, samples, now, log)
        far = forecast_week(window, samples, now, log, None, _half(-5000, -4000))
        self.assertEqual(dataclasses.asdict(far), dataclasses.asdict(plain))

    def test_weeks_at_half_rate_count_as_they_would_have_without_the_period(self) -> None:
        periods = _half(-3 * 168, 0)
        converted = _even_history(periods, 5, 72)
        self.assertAlmostEqual(converted.point, 60.0, delta=0.5)
        self.assertEqual(converted.repriced_weeks, 3)
        self.assertEqual(converted.tariff_now, 1.0)
        for (_, end), reported in zip(converted.past_weeks, (60.0, 60.0, 30.0, 30.0, 30.0)):
            self.assertAlmostEqual(end, reported)     # shown as Claude reported them, not converted
        self.assertAlmostEqual(_even_history(periods, 5, 72, known=()).point, 54.0, delta=1.0)

    def test_the_known_end_of_a_period_counts_before_it_is_reached(self) -> None:
        periods = _half(-3 * 168, 84)
        for hour, without_the_list in ((60, 34.0), (108, 38.0)):
            with self.subTest(hour=hour):
                self.assertAlmostEqual(_even_history(periods, 5, hour).point, 45.0, delta=0.5)
                self.assertAlmostEqual(_even_history(periods, 5, hour, known=()).point, without_the_list, delta=1.0)

    def test_log_weeks_match_measured_weeks_and_the_past_is_shown_as_reported(self) -> None:
        periods = _half(-3 * 168, 168)
        now = RESET - WEEK + 84 * 3600
        # two measured weeks and the running one in the period, before them one log week in it and one before it
        samples = _even_samples(periods, 2, 84)
        fc = forecast_week(Window("seven_day", samples[-1][1], RESET), samples, now,
                           _log(RESET - 4 * WEEK, 4, lambda h: 1.0), None, periods)
        self.assertAlmostEqual(fc.used, 15.0)
        self.assertAlmostEqual(fc.typical_now, 15.0, delta=0.01)   # all four weeks stand at the same height
        self.assertEqual([r for r, _ in fc.past_weeks], [RESET - 2 * WEEK, RESET - WEEK])
        for _, end in fc.past_weeks:
            self.assertAlmostEqual(end, 30.0)
        self.assertEqual([r for r, _ in fc.estimated_weeks], [RESET - 4 * WEEK, RESET - 3 * WEEK])
        for (_, end), expected in zip(fc.estimated_weeks, (60.0, 30.0)):
            self.assertAlmostEqual(end, expected, delta=0.01)
        self.assertEqual(fc.tariff_now, 0.5)

    def test_the_pace_of_the_last_day_is_compared_in_the_normal_tariff(self) -> None:
        fc = _even_history(_half(0, 84), 0, 108)
        self.assertAlmostEqual(fc.pace_ratio, 1.0)
        self.assertAlmostEqual(fc.pace_24h / fc.pace_avg_24h, 1.64, delta=0.005)     # as reported

    def test_the_pace_is_not_capped_at_the_limit(self) -> None:
        # 81 points at half rate are 162 in the normal tariff
        samples = [(RESET - WEEK + h * 3600, 0.75 * h, RESET) for h in range(1, 109)]
        fc = forecast_week(Window("seven_day", 81.0, RESET), samples, samples[-1][0], None, None, _half(0, 168))
        self.assertAlmostEqual(fc.pace_ratio, 1.0)

    def test_the_pace_ratio_needs_a_day_of_the_week_and_some_usage(self) -> None:
        self.assertIsNone(_even_history((), 0, 24).pace_ratio)
        self.assertAlmostEqual(_even_history((), 0, 25).pace_ratio, 1.0)
        now = RESET - WEEK + 48 * 3600
        self.assertIsNone(forecast_week(Window("seven_day", 0.0, RESET), [], now).pace_ratio)

    def test_the_measured_error_counts_with_the_mean_tariff_of_the_remaining_hours(self) -> None:
        periods = _half(0, 84)
        bench = {"by_distance": {str(d): {"e": 30.0, "n": 21} for d in range(1, 8)}}
        for hour, rate in ((42, 105 / 126), (84, 1.0)):
            samples = _even_samples(periods, 2, hour)
            now = RESET - WEEK + hour * 3600
            with self.subTest(hour=hour), mock.patch.object(forecast_module, "ERROR_BY_DAY", (0.0,) * 6):
                fc = forecast_week(Window("seven_day", samples[-1][1], RESET), samples, now, None, bench, periods)
                self.assertAlmostEqual(fc.point - fc.low, 30.0 * rate * 21 / 28)
        for hour, rate in ((0, 0.75), (42, 105 / 126), (84, 1.0), (167.5, 1.0)):
            self.assertAlmostEqual(metering.rest_rate(RESET - WEEK, hour, periods), rate, msg=hour)

    def test_the_week_standing_in_for_free_weeks_follows_the_tariff_of_the_running_week(self) -> None:
        samples = []
        for n in (3, 2, 1):
            samples += _readings(RESET - n * WEEK, lambda h: min(100.0, 1.25 * h))
        now = RESET - 1
        samples.append((now, 50.0, RESET))
        fc = forecast_week(Window("seven_day", 50.0, RESET), samples, now, None, None, _half(0, 100))
        self.assertAlmostEqual(fc.typical_now, 130.0, delta=0.5)   # 104 with an even week that knows no tariff


class NormalTariffKpiTests(unittest.TestCase):
    """Nine uneven weeks of one user, once without and once with a period at half rate."""

    FIRST = 1_800_000_000 // 3600 // 168 * 168 + 5            # epoch hour week 0 starts in
    SIZE = (50, 70, 60, 75, 90, 60, 130, 80, 70)              # normal points each week asks for
    RUNNING = len(SIZE) - 1
    NOW = (FIRST + RUNNING * 168 + 60) * 3600
    HALF = (metering.Period((FIRST + 4 * 168 + 40) * 3600, (FIRST + 8 * 168 + 30) * 3600, 0.5),)

    @classmethod
    def _world(cls, promoted: tuple):
        """Samples of weeks 2 to 8 up to now and the logs of all of them, with `promoted` in effect."""
        samples, log = [], []
        for n, size in enumerate(cls.SIZE):
            shape = [1 + (7 * h + 13 * n + h * h // 5) % 11 + (8 if (h // 24 + n) % 4 == 0 else 0)
                     for h in range(168)]
            used = 0.0
            for h in range(168):
                asked = size * shape[h] / sum(shape)
                log.append(0.0 if used >= 100 else asked * 1e6)
                if used < 100:
                    used = min(100.0, used + asked * metering.tariff_at((cls.FIRST + n * 168 + h) * 3600, promoted))
                if n >= 2:
                    samples.append(((cls.FIRST + n * 168 + h + 1) * 3600, used, (cls.FIRST + (n + 1) * 168) * 3600))
        logs = {"start_hour": cls.FIRST, "values": log[:cls.RUNNING * 168 + 60]}
        return [s for s in samples if s[0] <= cls.NOW], logs

    @classmethod
    def _kpis(cls, promoted: tuple, known: tuple):
        """Bench and forecast for the user who had `promoted`, computed with the list `known`."""
        samples, logs = cls._world(promoted)
        bench = benchmark.run(samples, logs, cls.NOW, known)
        window = Window("seven_day", samples[-1][1], (cls.FIRST + (cls.RUNNING + 1) * 168) * 3600)
        return bench, forecast_week(window, samples, cls.NOW, logs, bench, known)

    def _assert_close(self, expected, actual, path: str) -> None:
        if isinstance(expected, dict):
            self.assertEqual(list(expected), list(actual), path)
            for key in expected:
                self._assert_close(expected[key], actual[key], f"{path}.{key}")
        elif isinstance(expected, list):
            self.assertEqual(len(expected), len(actual), path)
            for n, (a, b) in enumerate(zip(expected, actual)):
                self._assert_close(a, b, f"{path}.{n}")
        elif isinstance(expected, float):
            self.assertAlmostEqual(actual, expected, delta=0.01 * abs(expected), msg=path)
        else:
            self.assertEqual(actual, expected, path)

    def test_the_accuracy_does_not_depend_on_a_period(self) -> None:
        _, plain = self._kpis((), ())
        _, promoted = self._kpis(self.HALF, self.HALF)
        self.assertAlmostEqual(plain.accuracy, 2.69, delta=0.005)
        self.assertAlmostEqual(promoted.accuracy, 2.69, delta=0.01 * 2.69)
        _, unlisted = self._kpis(self.HALF, ())
        self.assertAlmostEqual(unlisted.accuracy, 6.20, delta=0.005)

    def test_the_bench_and_k_do_not_depend_on_a_period(self) -> None:
        plain_bench, plain = self._kpis((), ())
        bench, promoted = self._kpis(self.HALF, self.HALF)
        for field in ("by_distance", "coverage_by_day", "first_day_by_hour", "hint"):
            self._assert_close(plain_bench[field], bench[field], field)
        for name, entry in plain_bench["candidates"].items():
            for field in ("by_day", "by_week"):    # by_day_log: who reaches the limit later really works more
                self._assert_close(entry[field], bench["candidates"][name][field], f"{name}.{field}")
        self._assert_close(plain.k, promoted.k, "k")
        self._assert_close(plain.pace_ratio, promoted.pace_ratio, "pace_ratio")


class ShippedPeriodsTests(TempHomeTestCase):
    def test_tests_run_without_the_shipped_periods(self) -> None:
        self.assertEqual(metering.ANNOUNCED, ())

    def test_the_forecasts_read_the_list_when_they_are_built(self) -> None:
        now = RESET - WEEK + 84 * 3600
        snapshot = Snapshot(now, "statusline", {"seven_day": Window("seven_day", 20.0, RESET)})
        with mock.patch.object(metering, "ANNOUNCED", _half(0, 168)):
            week, _, _ = forecasts.build_forecasts(snapshot, now)
        self.assertEqual(week.tariff_now, 0.5)


class BlendTests(unittest.TestCase):
    def test_point_mixes_the_amount_still_to_come_with_the_share_so_far(self) -> None:
        even = [[60.0 * h / 168 for h in range(169)], [100.0 * h / 168 for h in range(169)]]
        # past weeks at hour 84: 30 and 50, still to come 30 and 50; used 20 is half the typical 40
        self.assertAlmostEqual(blend(20.0, even, 84), 20 + 40 * 0.5 ** 0.5, delta=0.1)
        fc = _mid_week([60, 100], 20.0)
        self.assertAlmostEqual(fc.point, 48.3, delta=0.1)

    def test_a_week_that_fell_after_an_early_reset_never_pulls_the_point_below_used(self) -> None:
        start = RESET - 2 * WEEK
        # same window throughout: 60 at hour 90, then a confirmed drop to 20 and an end at 20
        fell = [(start + h * 3600, 60.0 * h / 90 if h <= 90 else 20.0, RESET - WEEK) for h in range(1, 169)]
        now = RESET - WEEK + 84 * 3600
        fc = forecast_week(Window("seven_day", 40.0, RESET), fell + [(now, 40.0, RESET)], now)
        self.assertGreaterEqual(fc.point, 40.0)

    def test_without_history_the_share_value_stays(self) -> None:
        fc = _mid_week([], 40.0)
        self.assertAlmostEqual(fc.point, 80.0, places=1)
        self.assertIsNone(blend(40.0, [], 84))

    def test_a_strong_week_keeps_at_least_the_share_in_the_upper_edge(self) -> None:
        fc = _mid_week([60, 60], 60.0)      # twice the typical 30 so far
        share_value = 60.0 / 0.5
        self.assertLess(fc.point, share_value)
        self.assertGreaterEqual(fc.high, share_value)
        self.assertAlmostEqual(fc.point, 60 + 30 * 2 ** 0.5, delta=0.1)

    def test_a_quiet_week_lies_between_amount_and_share(self) -> None:
        fc = _mid_week([60, 60], 15.0)      # half the typical 30 so far
        amount, share_value = 15.0 + 30.0, 15.0 / 0.5
        self.assertGreater(fc.point, share_value)
        self.assertLess(fc.point, amount)

    def test_a_quiet_start_of_the_past_weeks_does_not_inflate_the_factor(self) -> None:
        flat_start = [[0.5 if h < 84 else 100.0 * h / 168 for h in range(169)]] * 2
        flat_start = [w[:84] + [100.0] * 85 for w in flat_start]
        # typical 0.5 is under 3 % of 100: the floor of 3 points divides instead, 10 used is 3.3 times that
        self.assertAlmostEqual(blend(10.0, flat_start, 20), 10.0 + 99.5 * (10.0 / 3.0) ** 0.5, places=6)
        self.assertIsNone(blend(10.0, [[0.0] * 169], 84))   # mean end 0: nothing to compare

    def test_a_small_typical_level_is_floored_at_three_percent_of_the_mean_end(self) -> None:
        quiet = [[0.0] * 168 + [60.0]] * 2    # typical 0 at hour 20, floor 3 % of 60 = 1.8
        self.assertAlmostEqual(blend(3.0, quiet, 20), 3.0 + 60.0 * (3.0 / 1.8) ** 0.5, places=6)
        self.assertIsNone(blend(0.0, quiet, 20))   # nothing used yet: no own value to scale by

    def test_above_the_floor_the_blend_is_unchanged(self) -> None:
        even = [[60.0 * h / 168 for h in range(169)], [100.0 * h / 168 for h in range(169)]]
        self.assertAlmostEqual(blend(0.0, even, 84), 0.0, places=9)   # over the floor, used 0 is a value, as before

    def test_curve_runs_from_used_to_point_along_the_rhythm(self) -> None:
        fc = _mid_week([60, 100], 20.0)
        self.assertEqual(fc.curve[0], (84.0, 20.0))
        self.assertAlmostEqual(fc.curve[-1][1], fc.point, places=6)
        by_hour = dict(fc.curve)
        self.assertAlmostEqual(by_hour[126.0], 20.0 + (fc.point - 20.0) * 0.5, delta=0.01)   # share 0.75 of 0.5..1
        self.assertAlmostEqual(fc.band[-1][1], fc.low, places=6)
        self.assertAlmostEqual(fc.band[-1][2], fc.high, places=6)

    def test_status_factor_and_limit_follow_the_point(self) -> None:
        fc = _mid_week([60, 60], 60.0)
        self.assertGreater(fc.point, 100)
        self.assertAlmostEqual(fc.factor, pace_factor(60.0, fc.point))
        self.assertEqual(fc.status, status_for(60.0, fc.point))
        self.assertIsNotNone(fc.limit_at)

    def test_confidence_does_not_change(self) -> None:
        history = []
        for k, end in enumerate([70, 75, 72, 68], start=1):
            history += synthetic_week(RESET - k * WEEK, end)
        now = RESET - WEEK + 76 * 3600
        current = synthetic_week(RESET, 72, until=int(now))
        fc = forecast_week(Window("seven_day", current[-1][1], RESET), history + current, now)
        self.assertAlmostEqual(fc.confidence, 0.6666666666666666, places=9)

    def test_no_log_activity_this_week_is_no_error(self) -> None:
        start = RESET - WEEK
        log = {"start_hour": (start - 3 * WEEK) // 3600, "values": [1.0] * (3 * 168) + [0.0] * 84}
        fc = _mid_week([60, 100], 20.0, log)
        self.assertGreater(fc.point, 20.0)
        self.assertGreater(len(fc.estimated_weeks), 0)


class BandTests(unittest.TestCase):
    def test_width_follows_the_days_to_the_reset(self) -> None:
        for now_h, day in ((0, 0.41), (143, 0.09), (150, 0.08), (156, 0.08), (168, 0.08), (24, 0.41), (48, 0.17)):
            with self.subTest(now_h=now_h):
                self.assertAlmostEqual(error_for_day(None, now_h, 100.0), 100.0 * day, places=6)

    def test_band_is_the_table_around_the_point_with_a_floor_of_two_points(self) -> None:
        fc = _mid_week([60, 100], 20.0)                  # 3.5 days to the reset count as day 3: 0.09
        self.assertAlmostEqual(fc.high, max(40.0, fc.point + max(2.0, 0.09 * fc.point)), delta=0.01)
        self.assertAlmostEqual(fc.low, max(20.0, fc.point - max(2.0, 0.09 * fc.point)), delta=0.01)
        now = RESET - 12 * 3600
        quiet = [(now, 10.0, RESET)] + shaped_week(RESET - WEEK, 10.0)
        fc = forecast_week(Window("seven_day", 10.0, RESET), quiet, now)
        self.assertAlmostEqual(fc.high - fc.point, 2.0, delta=0.01)   # 0.08 of about 10 is under 2

    def test_without_any_blend_there_is_no_band(self) -> None:
        fc = forecast_week(Window("seven_day", 10.0, RESET), [], RESET - WEEK + 3 * 3600)
        self.assertIsNone(fc.low)
        self.assertIsNone(fc.high)


class BacktestTests(unittest.TestCase):
    def test_accuracy_is_the_error_of_the_blend_at_mid_week(self) -> None:
        # Errors at mid-week for ends 60, 100, 60, 100, 60 after the first two weeks: 4.64, 7.18, 4.64, 6.41, 4.64
        fc = _mid_week([60, 100, 60, 100, 60, 100, 60], 45.0)
        self.assertAlmostEqual(fc.accuracy, 5.50, delta=0.05)
        self.assertEqual(fc.stage, 3)

    def test_a_checked_week_does_not_see_the_weeks_after_it(self) -> None:
        first = RESET - 8 * WEEK
        # every week has a different percent per log activity, so a k from later weeks would differ
        weeks = [WeekHistory(first + n * WEEK, [(10.0 + 5 * n) * h / 168 for h in range(169)]) for n in range(1, 7)]
        log = {"start_hour": (first - WEEK) // 3600, "values": [1.0] * (8 * 168)}
        full = _backtest_errors(KnownPast(weeks, log))
        self.assertEqual(len(full), 4)
        for n in range(3, 6):
            self.assertEqual(_backtest_errors(KnownPast(weeks[:n], log)), full[:n - 2])

    def test_no_look_ahead_in_forecast_and_accuracy(self) -> None:
        start = RESET - WEEK
        values = [1.0 + (n % 7) * 0.3 for n in range(8 * 168)]
        first = (RESET - 8 * WEEK) // 3600
        ends = [60, 100, 50, 90, 70, 80, 65]
        base = _mid_week(ends, 30.0, {"start_hour": first + 168 * 0, "values": values[:7 * 168 + 84]})
        later = [(RESET - WEEK + 90 * 3600, 99.0, RESET), (RESET + 3600, 5.0, RESET + WEEK)]
        altered_values = values[:7 * 168 + 84] + [50.0] * 200
        changed = _mid_week(ends, 30.0, {"start_hour": first, "values": altered_values}, extra=later)
        for name in ("point", "low", "high", "accuracy", "k", "confidence"):
            self.assertEqual(getattr(base, name), getattr(changed, name), name)
        self.assertIsNotNone(base.k)


    def test_beyond_the_limit_there_is_nothing_to_miss(self) -> None:
        self.assertEqual((miss(130.0, 100.0), miss(90.0, 100.0)), (0.0, 10.0))
        self.assertEqual((miss(130.0, 80.0), miss(90.0, 80.0)), (50.0, 10.0))

    def _errors_after_a_week_at_double_rate(self, level_at) -> list:
        """Mid-week errors in the normal tariff; the third week counted twice and reads `level_at(hour)`."""
        samples = [s for n in (3, 2) for s in shaped_week(RESET - n * WEEK, 80.0)]
        measured = measured_weeks(samples + _readings(RESET - WEEK, level_at), RESET)
        twice = (metering.Period(RESET - 2 * WEEK, RESET - WEEK, 2.0),)
        return _backtest_errors(KnownPast(metering.in_normal(measured, None, twice), None))

    def test_a_week_that_stopped_below_100_in_the_normal_tariff_is_only_a_lower_bound(self) -> None:
        # stopped at hour 100, which is 50 points in the normal tariff; the forecast is far above that
        self.assertEqual(self._errors_after_a_week_at_double_rate(lambda h: min(100.0, float(h))), [0.0])

    def test_nothing_is_foreseen_after_the_stop_of_a_week_below_100(self) -> None:
        # at the limit from hour 50: at mid-week 50 normal points are used, but the week was over
        self.assertEqual(self._errors_after_a_week_at_double_rate(lambda h: min(100.0, 2.0 * h)), [])

    def _errors_after_two_even_weeks(self, level_at) -> list:
        samples = [s for n in (3, 2) for s in shaped_week(RESET - n * WEEK, 80.0)]
        return _backtest_errors(KnownPast(measured_weeks(samples + _readings(RESET - WEEK, level_at), RESET), None))

    def test_a_week_that_ended_at_the_limit_is_hit_by_any_forecast_above_it(self) -> None:
        # at mid-week 75 % are used, the forecast is far above 100
        self.assertEqual(self._errors_after_two_even_weeks(lambda h: min(100.0, h * 75.0 / 84)), [0.0])

    def test_a_week_already_at_the_limit_at_mid_week_is_not_checked(self) -> None:
        self.assertEqual(self._errors_after_two_even_weeks(lambda h: min(100.0, 2.0 * h)), [])
        # at the limit at mid-week and reset afterwards: nothing was left to foresee there either
        self.assertEqual(self._errors_after_two_even_weeks(lambda h: min(100.0, 2.0 * h) if h < 100 else 30.0), [])


class BenchBandTests(TempHomeTestCase):
    NOW = 1_800_000_000

    def write(self, **overrides) -> None:
        data = {"bench_version": 2, "generated_at": self.NOW - 3600, "by_distance": {"1": {"e": 16.0, "n": 7}}}
        data.update(overrides)
        write_json_atomic(paths.benchmark_file(), data)

    def test_a_good_file_is_read(self) -> None:
        self.write()
        self.assertEqual(forecasts.read_bench(self.NOW)["by_distance"]["1"]["n"], 7)

    def test_missing_old_unreadable_or_foreign_file_means_the_table(self) -> None:
        self.assertIsNone(forecasts.read_bench(self.NOW))                       # missing
        self.write(generated_at=self.NOW - 172800)
        self.assertIsNotNone(forecasts.read_bench(self.NOW))                    # exactly 48 hours still counts
        self.write(generated_at=self.NOW - 172801)
        self.assertIsNone(forecasts.read_bench(self.NOW))                       # 48 hours and a second
        self.write(bench_version=1)          # measured with the former error measure
        self.assertIsNone(forecasts.read_bench(self.NOW))
        self.write(generated_at="gestern")
        self.assertIsNone(forecasts.read_bench(self.NOW))
        paths.benchmark_file().write_text("{kaputt", encoding="utf-8")
        self.assertIsNone(forecasts.read_bench(self.NOW))
        week = forecast_week(Window("seven_day", 40.0, RESET), [], RESET - WEEK / 2, None, None)
        self.assertIsNotNone(week.high)   # no file, no error: the table band

    def test_a_file_counts_only_with_the_periods_in_use(self) -> None:
        half = _half(0, 168)
        listed = [{"start": half[0].start, "end": half[0].end, "factor": 0.5}]
        self.write()                                             # no `periods`: an empty list
        self.assertIsNotNone(forecasts.read_bench(self.NOW, ()))
        self.assertIsNone(forecasts.read_bench(self.NOW, half))
        self.write(periods=listed)
        self.assertIsNotNone(forecasts.read_bench(self.NOW, half))
        self.assertIsNone(forecasts.read_bench(self.NOW, ()))
        self.assertIsNone(forecasts.read_bench(self.NOW, _half(0, 24)))

    def test_file_age_follows_generated_at_not_the_file_time(self) -> None:
        self.write(generated_at=self.NOW - 3 * 86400)
        paths.benchmark_file().touch()
        self.assertIsNone(forecasts.read_bench(self.NOW))

    def test_measured_error_is_weighed_against_the_table(self) -> None:
        with mock.patch.object(forecast_module, "ERROR_BY_DAY", (0.10,) * 6):
            for bench, expected in (({"by_distance": {}}, 8.0),                                    # n = 0
                                    ({"by_distance": {"1": {"e": 16.0, "n": 0}}}, 8.0),
                                    ({"by_distance": {"1": {"e": 16.0, "n": 7}}}, 12.0),
                                    ({"by_distance": {"1": {"e": 16.0, "n": 21}}}, 14.0),
                                    (None, 8.0), ({"by_distance": "kaputt"}, 8.0),
                                    ({"by_distance": {"1": {"e": "x", "n": 3}}}, 8.0)):
                with self.subTest(bench=bench):
                    self.assertAlmostEqual(error_for_day(bench, 150, 80.0), expected)

    def test_a_malformed_or_absurd_measurement_means_the_table(self) -> None:
        with mock.patch.object(forecast_module, "ERROR_BY_DAY", (0.10,) * 6):
            for entry in ({"e": 16.0, "n": float("inf")}, {"e": 16.0, "n": 10 ** 400}, {"e": 1e308, "n": 7},
                          {"e": -5.0, "n": 7}, {"e": 16.0, "n": -3}, {"e": float("nan"), "n": 7}):
                with self.subTest(entry=entry):
                    self.assertAlmostEqual(error_for_day({"by_distance": {"1": entry}}, 150, 80.0), 8.0)

    def test_the_distance_to_the_reset_picks_the_entry_not_the_weekday(self) -> None:
        bench = {"by_distance": {"1": {"e": 1.0, "n": 7}, "6": {"e": 30.0, "n": 7}}}
        self.assertAlmostEqual(error_for_day(bench, 150, 100.0), (7 * 1.0 + 7 * 8.0) / 14)   # day 6, distance 1
        self.assertAlmostEqual(error_for_day(bench, 24, 100.0), (7 * 30.0 + 7 * 41.0) / 14)   # day 1, distance 6, table day 1

    def test_forecast_week_widens_the_band_with_the_measured_error(self) -> None:
        now = RESET - 12 * 3600
        samples = shaped_week(RESET - WEEK, 60) + [(now, 55.0, RESET)]
        plain = forecast_week(Window("seven_day", 55.0, RESET), samples, now)
        measured = forecast_week(Window("seven_day", 55.0, RESET), samples, now, None,
                                 {"by_distance": {"1": {"e": 30.0, "n": 21}}})
        self.assertGreater(measured.high - measured.point, plain.high - plain.point)
        self.assertEqual(measured.point, plain.point)


class EarlyWeekTests(unittest.TestCase):
    def _at(self, hour, used, ends, power=1.0):
        samples = []
        for n, end in enumerate(ends, start=1):
            samples += shaped_week(RESET - n * WEEK, end, power)
        now = RESET - WEEK + int(hour * 3600)
        samples.append((now, used, RESET))
        return forecast_week(Window("seven_day", used, RESET), samples, now)

    def test_a_forecast_exists_as_soon_as_earlier_weeks_give_a_value(self) -> None:
        fc = self._at(8.4, 3.0, [60, 100])  # 5 % of the week
        self.assertLess(fc.elapsed, 10.0)
        self.assertNotEqual(fc.status, STATUS_EARLY)
        self.assertGreater(fc.point, fc.used)
        self.assertIsNotNone(fc.low)
        self.assertIsNotNone(fc.high)
        self.assertIsNotNone(fc.factor)

    def test_a_forecast_with_floor_runs_when_earlier_weeks_held_almost_nothing(self) -> None:
        fc = self._at(17.8, 3.0, [60] * 6, power=20.0)  # 10.6 %; past weeks held almost nothing by now
        self.assertGreater(fc.elapsed, 10.0)
        self.assertNotEqual(fc.status, STATUS_EARLY)
        self.assertIsNotNone(fc.low)
        self.assertIsNotNone(fc.high)
        self.assertIsNotNone(fc.factor)
        share_value = fc.used / (fc.target_now / 100)
        self.assertNotAlmostEqual(fc.point, share_value, places=3)   # with earlier weeks the share value is no point
        other = self._at(17.0, 5.0, [60], power=20.0)
        self.assertGreaterEqual(other.target_now, 3.0)
        self.assertNotAlmostEqual(other.point, 5.0 / (other.target_now / 100), places=3)

    def test_before_ten_percent_the_floor_gives_a_point_and_the_profile_share_stays_out_of_the_band(self) -> None:
        fc = self._at(12.0, 8.0, [60], power=20.0)  # 7 % of the week; the profile share is already past 3 %
        self.assertLess(fc.elapsed, 10.0)
        self.assertGreaterEqual(fc.target_now, 3.0)
        self.assertNotEqual(fc.status, STATUS_EARLY)
        self.assertGreater(fc.point, fc.used)
        expected = fc.point + max(forecast_module.MIN_HALF_WIDTH, forecast_module.error_for_day(None, 12.0, fc.point))
        self.assertAlmostEqual(fc.high, expected, places=6)
        self.assertGreater(fc.used / (fc.target_now / 100), expected)   # the share value would have lifted the edge

    def test_without_own_usage_the_week_stays_early_even_with_earlier_weeks(self) -> None:
        fc = self._at(17.0, 0.0, [60], power=20.0)  # 10.1 %; the profile share is over 3 %, but weeks to compare exist
        self.assertGreaterEqual(fc.target_now, 3.0)
        self.assertEqual(fc.status, STATUS_EARLY)
        self.assertIsNone(fc.low)
        self.assertIsNone(fc.factor)

    def test_without_earlier_weeks_the_share_value_waits_for_ten_percent(self) -> None:
        before = self._at(12.0, 5.0, [])  # 7 %
        self.assertEqual(before.status, STATUS_EARLY)
        self.assertIsNone(before.factor)
        after = self._at(17.0, 5.0, [])   # 10.1 %
        self.assertNotEqual(after.status, STATUS_EARLY)
        self.assertAlmostEqual(after.point, 5.0 / (after.target_now / 100), places=3)

    def test_the_limit_goes_before_early(self) -> None:
        fc = self._at(2.0, 100.0, [60, 100])
        self.assertEqual(fc.status, STATUS_LIMITED)


class FiveHourTests(unittest.TestCase):
    def test_same_percent_different_meaning(self) -> None:
        reset = 1_800_000_000
        late = forecast_linear(Window("five_hour", 22.0, reset), now=reset - 20 * 60)
        early = forecast_linear(Window("five_hour", 22.0, reset), now=reset - 4 * 3600 - 50 * 60)
        self.assertEqual(late.status, STATUS_ROOM)
        self.assertEqual(early.status, STATUS_EARLY)
        self.assertIsNone(early.factor)
        self.assertIsNotNone(late.factor)
        busy = forecast_linear(Window("five_hour", 40.0, reset), now=reset - 4 * 3600)
        self.assertEqual(busy.status, STATUS_EASE)


if __name__ == "__main__":
    unittest.main()
