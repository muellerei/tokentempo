from __future__ import annotations

import unittest

from helpers import WEEK, synthetic_week
from tokentempo.forecast import (STATUS_EARLY, STATUS_EASE, STATUS_LIMITED, STATUS_ON_PACE, STATUS_ROOM,
                                   forecast_linear, forecast_week, pace_factor, status_for)
from tokentempo.model import Window

RESET = 1_800_000_000


class StatusTests(unittest.TestCase):
    def test_factor(self) -> None:
        self.assertAlmostEqual(pace_factor(40, 80), 1.5)    # 60 left, 40 expected
        self.assertAlmostEqual(pace_factor(60, 120), 2 / 3)
        self.assertEqual(pace_factor(50, 50), float("inf"))

    def test_thresholds(self) -> None:
        self.assertEqual(status_for(5, 2, 300), STATUS_EARLY)
        self.assertEqual(status_for(50, 40, 80), STATUS_ROOM)       # factor 1.5
        self.assertEqual(status_for(50, 50, 95), STATUS_ON_PACE)    # factor 1.11
        self.assertEqual(status_for(50, 50, 100), STATUS_ON_PACE)   # factor 1.0
        self.assertEqual(status_for(50, 50, 101), STATUS_EASE)
        self.assertEqual(status_for(80, 100, 120), STATUS_LIMITED)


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

    def test_partial_first_week_is_ignored(self) -> None:
        start = RESET - 2 * WEEK
        partial = [(start + 4 * 86400, 50.0, RESET - WEEK)]
        fc = forecast_week(Window("seven_day", 30.0, RESET), partial, RESET - WEEK / 2)
        self.assertEqual(fc.weeks_of_history, 0)


class FiveHourTests(unittest.TestCase):
    def test_same_percent_different_meaning(self) -> None:
        reset = 1_800_000_000
        late = forecast_linear(Window("five_hour", 22.0, reset), now=reset - 20 * 60)
        early = forecast_linear(Window("five_hour", 22.0, reset), now=reset - 4 * 3600 - 50 * 60)
        self.assertEqual(late.status, STATUS_ROOM)
        self.assertEqual(early.status, STATUS_EARLY)
        busy = forecast_linear(Window("five_hour", 40.0, reset), now=reset - 4 * 3600)
        self.assertEqual(busy.status, STATUS_EASE)


if __name__ == "__main__":
    unittest.main()
