"""Budget state for agents (budget.json): tightness, hysteresis, decision flags, writing and reading."""

from __future__ import annotations

import json
import math
import time
import unittest
from unittest import mock

from helpers import TempHomeTestCase, WEEK

from tokentempo import app, budget, locking, metering, paths
from tokentempo.config import Config
from tokentempo.forecast import (STATUS_EARLY, STATUS_EASE, STATUS_LIMITED, STATUS_ON_PACE, STATUS_ROOM, Forecast,
                                 forecast_week)
from tokentempo.model import Snapshot, Window

NOW = 1_796_071_626
WEEK_RESET = NOW + 2 * 86400
FIVE_RESET = NOW + 3600


def fc(window: str = "seven_day", used: float = 60.0, point: float = 90.0, factor: float = 1.1,
       status: str = STATUS_ON_PACE, elapsed: float = 70.0, confidence: float = 0.7,
       accuracy: float = None) -> Forecast:
    return Forecast(window=window, used=used, elapsed=elapsed, status=status, stage=2, point=point,
                    factor=factor, confidence=confidence, accuracy=accuracy)


def snap(observed_at: int = NOW, five: bool = False, week: bool = True) -> Snapshot:
    windows = {}
    if week:
        windows["seven_day"] = Window("seven_day", 60.0, WEEK_RESET)
    if five:
        windows["five_hour"] = Window("five_hour", 30.0, FIVE_RESET)
    return Snapshot(observed_at, "statusline", windows, plan="Max 20x")


def compute(week=None, five=None, previous=None, snapshot=None, config=None, now=NOW):
    return budget.compute_budget(snapshot or snap(five=five is not None), week, five, previous,
                                 config or Config(), now)


class LevelTests(unittest.TestCase):
    def test_hysteresis_keeps_onpace_until_clearly_below(self) -> None:
        first = compute(week=fc(factor=1.1))
        self.assertEqual(first["windows"]["week"]["level"], STATUS_ON_PACE)
        stays = compute(week=fc(factor=0.98, status=STATUS_EASE, point=101), previous=first)
        self.assertEqual(stays["windows"]["week"]["level"], STATUS_ON_PACE)
        flips = compute(week=fc(factor=0.94, status=STATUS_EASE, point=103), previous=stays)
        self.assertEqual(flips["windows"]["week"]["level"], STATUS_EASE)

    def test_new_window_resets_hysteresis(self) -> None:
        before = compute(week=fc(factor=0.9, status=STATUS_EASE))
        self.assertEqual(before["windows"]["week"]["level"], STATUS_EASE)
        before["windows"]["week"]["reset_at"] = WEEK_RESET - WEEK
        after = compute(week=fc(factor=0.98, status=STATUS_EASE), previous=before)
        self.assertEqual(after["windows"]["week"]["level"], STATUS_EASE)
        fresh = compute(week=fc(factor=1.02), previous=before)
        self.assertEqual(fresh["windows"]["week"]["level"], STATUS_ON_PACE)

    def test_small_reset_difference_keeps_hysteresis(self) -> None:
        before = compute(week=fc(factor=1.1))
        before["windows"]["week"]["reset_at"] = WEEK_RESET - 120
        result = compute(week=fc(factor=0.98, status=STATUS_EASE), previous=before)
        self.assertEqual(result["windows"]["week"]["level"], STATUS_ON_PACE)

    def test_stale_previous_resets_hysteresis(self) -> None:
        old = compute(week=fc(factor=1.1), now=NOW - 3600)
        old["observed_at"] = NOW - 3600
        result = compute(week=fc(factor=0.98, status=STATUS_EASE), previous=old)
        self.assertEqual(result["windows"]["week"]["level"], STATUS_EASE)

    def test_hint_has_two_point_hysteresis(self) -> None:
        on = compute(week=fc(point=91))
        self.assertTrue(on["windows"]["week"]["hint"])
        stays = compute(week=fc(point=89), previous=on)
        self.assertTrue(stays["windows"]["week"]["hint"])
        off = compute(week=fc(point=87), previous=stays)
        self.assertFalse(off["windows"]["week"]["hint"])
        self.assertFalse(compute(week=fc(point=89))["windows"]["week"]["hint"])

    def test_early_and_limited_pass_through(self) -> None:
        early = compute(week=fc(status=STATUS_EARLY, elapsed=5, factor=3.0))
        self.assertEqual(early["windows"]["week"]["level"], STATUS_EARLY)
        limited = compute(week=fc(status=STATUS_LIMITED, used=100, factor=0.0))
        self.assertEqual(limited["windows"]["week"]["level"], STATUS_LIMITED)

    def test_infinite_factor_is_null(self) -> None:
        result = compute(week=fc(used=0, point=0, factor=math.inf, status=STATUS_ROOM))
        self.assertIsNone(result["windows"]["week"]["factor"])
        json.dumps(result, allow_nan=False)


class LimitAtTests(unittest.TestCase):
    def test_limit_at_is_taken_from_the_forecast(self) -> None:
        forecast = fc(status=STATUS_EASE, factor=0.8)
        forecast.limit_at = WEEK_RESET - 3600
        self.assertEqual(compute(week=forecast)["windows"]["week"]["limit_at"], WEEK_RESET - 3600)

    def test_limit_at_null_without_expected_limit(self) -> None:
        self.assertIsNone(compute(week=fc())["windows"]["week"]["limit_at"])

    def test_limit_at_null_when_early(self) -> None:
        forecast = fc(status=STATUS_EARLY)
        forecast.limit_at = WEEK_RESET - 3600
        self.assertIsNone(compute(week=forecast)["windows"]["week"]["limit_at"])

    def test_limit_at_null_when_limited(self) -> None:
        forecast = fc(status=STATUS_LIMITED)
        forecast.limit_at = WEEK_RESET - 3600
        self.assertIsNone(compute(week=forecast)["windows"]["week"]["limit_at"])

    def test_limit_at_after_reset_is_null(self) -> None:
        forecast = fc(status=STATUS_EASE, factor=0.9)
        forecast.limit_at = WEEK_RESET + 60
        self.assertIsNone(compute(week=forecast)["windows"]["week"]["limit_at"])

    def test_limit_at_per_window(self) -> None:
        five = fc("five_hour", status=STATUS_EASE, factor=0.5)
        five.limit_at = FIVE_RESET - 600
        result = compute(week=fc(), five=five)["windows"]
        self.assertEqual(result["five"]["limit_at"], FIVE_RESET - 600)
        self.assertIsNone(result["week"]["limit_at"])

    def test_limit_at_alone_does_not_force_a_write(self) -> None:
        a = compute(week=fc())
        forecast = fc()
        forecast.limit_at = WEEK_RESET - 60
        b = compute(week=forecast)
        self.assertEqual(budget._significant(a), budget._significant(b))


class FlagTests(unittest.TestCase):
    def test_early_week_blocks_decisions(self) -> None:
        result = compute(week=fc(status=STATUS_EARLY, elapsed=5))
        self.assertFalse(result["decision_allowed"])

    def test_low_confidence_blocks_decisions(self) -> None:
        self.assertFalse(compute(week=fc(confidence=0.4))["decision_allowed"])
        self.assertTrue(compute(week=fc(confidence=0.5))["decision_allowed"])

    def test_upgrade_needs_proven_accuracy(self) -> None:
        room = dict(factor=1.6, status=STATUS_ROOM, confidence=0.7)
        self.assertFalse(compute(week=fc(**room, accuracy=None))["upgrade_allowed"])
        self.assertTrue(compute(week=fc(**room, accuracy=6.0))["upgrade_allowed"])
        self.assertFalse(compute(week=fc(**room, accuracy=14.0))["upgrade_allowed"])
        self.assertFalse(compute(week=fc(factor=1.1, accuracy=6.0))["upgrade_allowed"])

    def test_upgrade_reads_only_the_accuracy_value_not_how_it_is_measured(self) -> None:
        # accuracy is the mean error of the displayed forecast (the mid-week backtest), so a new way of
        # forecasting changes the value; the limit and the flags derived from it stay as they are
        room = dict(factor=1.6, status=STATUS_ROOM, confidence=0.7)
        self.assertTrue(compute(week=fc(**room, accuracy=10.0))["upgrade_allowed"])
        self.assertFalse(compute(week=fc(**room, accuracy=10.1))["upgrade_allowed"])
        self.assertTrue(compute(week=fc(**room, accuracy=0.0))["upgrade_allowed"])

    def test_missing_week_is_unknown(self) -> None:
        result = budget.compute_budget(snap(week=False, five=True), None, fc(window="five_hour"), None,
                                       Config(), NOW)
        self.assertEqual(result["status"], "unknown")

    def test_tightest_window(self) -> None:
        both = compute(week=fc(factor=1.1), five=fc(window="five_hour", factor=0.8, status=STATUS_EASE,
                                                       elapsed=50, confidence=0.0))
        self.assertEqual(both["tightest"], "five")
        self.assertTrue(both["decision_allowed"])  # the 5-hour window has no confidence; choice follows the week

    def test_young_five_hour_window_does_not_count(self) -> None:
        young = compute(week=fc(factor=1.1), five=fc(window="five_hour", factor=0.8, status=STATUS_EASE,
                                                        point=120, elapsed=10))
        self.assertEqual(young["tightest"], "week")
        grown = compute(week=fc(factor=1.1), five=fc(window="five_hour", factor=0.8, status=STATUS_EASE,
                                                        point=120, elapsed=25))
        self.assertEqual(grown["tightest"], "five")

    def test_schema_fields(self) -> None:
        result = compute(week=fc())
        for key in ("version", "observed_at", "status", "plan", "tightest", "decision_allowed",
                    "upgrade_allowed", "windows"):
            self.assertIn(key, result)
        week = result["windows"]["week"]
        for key in ("used_pct", "forecast_pct", "factor", "level", "hint", "reset_at", "elapsed_pct",
                    "confidence", "accuracy", "limit_at"):
            self.assertIn(key, week)
        self.assertIsNone(result["windows"]["five"])
        self.assertEqual(result["plan"], "Max 20x")


class TypicalWeekTests(unittest.TestCase):
    def test_the_share_of_the_same_tokens_follows_the_tariff_that_holds_now(self) -> None:
        start = (WEEK_RESET - WEEK) // 3600 * 3600     # the running week, on a full hour
        periods = (metering.Period(start - 2 * WEEK, start + 84 * 3600, 0.5),)   # two weeks before, half of this one
        samples = [(start - n * WEEK + (h + 1) * 3600, (30.0 if n <= 2 else 60.0) * (h + 1) / 168,
                    start - (n - 1) * WEEK) for n in (4, 3, 2, 1) for h in range(168)]
        snapshot = Snapshot(NOW, "statusline", {"seven_day": Window("seven_day", 10.0, start + WEEK)})
        shares = []
        for hour in (83, 85):
            log = {"start_hour": (start - 4 * WEEK) // 3600, "values": [1.0] * (4 * 168 + hour)}
            now = start + hour * 3600
            week = forecast_week(snapshot.windows["seven_day"], samples, now, log, None, periods)
            tokens, percent = budget.typical_week(log, snapshot, week, now)
            shares.append(percent / tokens)
        self.assertAlmostEqual(shares[1], 2 * shares[0])


class FileTests(TempHomeTestCase):
    def _save(self, observed_at: int) -> Snapshot:
        snapshot = snap(observed_at)
        app.save_snapshot(snapshot, None)
        return snapshot

    def test_update_writes_and_reads_back(self) -> None:
        snapshot = self._save(NOW)
        with mock.patch.object(budget, "build_forecasts", return_value=(fc(), None, None)):
            budget.update_budget(snapshot, NOW, Config(), changed=True)
        data = json.loads(paths.budget_file().read_text())
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["written_at"], NOW)
        self.assertEqual(budget.read_budget(NOW + 60, Config())["status"], "ok")

    def test_old_observation_reads_as_unknown(self) -> None:
        snapshot = self._save(NOW)
        with mock.patch.object(budget, "build_forecasts", return_value=(fc(), None, None)):
            budget.update_budget(snapshot, NOW, Config(), changed=True)
        data = json.loads(paths.budget_file().read_text())
        data["written_at"] = NOW + 31 * 60
        paths.budget_file().write_text(json.dumps(data))
        self.assertEqual(budget.read_budget(NOW + 31 * 60, Config())["status"], "unknown")

    def test_missing_or_broken_file_reads_as_unknown(self) -> None:
        self.assertEqual(budget.read_budget(NOW, Config()), {"version": 2, "status": "unknown"})
        paths.budget_file().write_text('{"version": 2, "status": "ok", "obs')
        self.assertEqual(budget.read_budget(NOW, Config())["status"], "unknown")

    def test_writes_are_throttled(self) -> None:
        snapshot = self._save(NOW)
        with mock.patch.object(budget, "build_forecasts", return_value=(fc(), None, None)), \
             mock.patch.object(budget, "write_json_atomic", wraps=budget.write_json_atomic) as write:
            budget.update_budget(snapshot, NOW, Config(), changed=True)
            budget.update_budget(snapshot, NOW + 60, Config(), changed=True)
            self.assertEqual(write.call_count, 1)
        with mock.patch.object(budget, "build_forecasts",
                               return_value=(fc(factor=0.9, status=STATUS_EASE, point=105), None, None)), \
             mock.patch.object(budget, "write_json_atomic", wraps=budget.write_json_atomic) as write:
            budget.update_budget(snapshot, NOW + 120, Config(), changed=True)
            self.assertEqual(write.call_count, 1)

    def test_unchanged_snapshot_skips_forecast(self) -> None:
        snapshot = self._save(NOW)
        with mock.patch.object(budget, "build_forecasts", return_value=(fc(), None, None)):
            budget.update_budget(snapshot, NOW, Config(), changed=True)
        with mock.patch.object(budget, "build_forecasts", return_value=(fc(), None, None)) as forecasts:
            budget.update_budget(snapshot, NOW + 60, Config(), changed=False)
            forecasts.assert_not_called()
            budget.update_budget(snapshot, NOW + 301, Config(), changed=False)
            forecasts.assert_called_once()

    def test_the_beginning_and_end_of_a_period_are_written_at_once(self) -> None:
        snapshot = self._save(NOW)
        period = {"start": NOW + 30, "end": NOW + 90, "factor": 0.5}
        for now, factor, phase in ((NOW, 1.0, "upcoming"), (NOW + 60, 0.5, "running"), (NOW + 120, 1.0, "ended")):
            week = fc()
            week.metering_state = {"factor": factor, "repriced_weeks": 2, "periods": [{**period, "phase": phase}]}
            with self.subTest(phase), mock.patch.object(budget, "build_forecasts", return_value=(week, None, None)):
                budget.update_budget(snapshot, now, Config(), changed=True)
                written = json.loads(paths.budget_file().read_text())["windows"]["week"]["metering"]
                self.assertEqual(written, week.metering_state)

    def _payload(self, used: float, resets: int) -> str:
        return json.dumps({"rate_limits": {"seven_day": {"used_percentage": used, "resets_at": resets}}})

    def test_statusline_writes_budget_and_skips_unchanged(self) -> None:
        now = time.time()
        resets = int(now + WEEK // 2)
        with mock.patch.object(budget, "build_forecasts", return_value=(fc(), None, None)) as forecasts:
            app.handle_statusline(self._payload(40, resets), Config(), now)
            self.assertEqual(json.loads(paths.budget_file().read_text())["status"], "ok")
            app.handle_statusline(self._payload(40, resets), Config(), now + 30)
            self.assertEqual(forecasts.call_count, 1)
            app.handle_statusline(self._payload(41, resets), Config(), now + 60)
            self.assertEqual(forecasts.call_count, 2)

    def test_collect_and_json_write_budget(self) -> None:
        now = time.time()
        app.save_snapshot(Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 30, int(now + WEEK / 2))}),
                          None)
        app.collect(config=Config(), now=now)
        self.assertEqual(json.loads(paths.budget_file().read_text())["status"], "ok")
        paths.budget_file().unlink()
        app.export_json(Config(), now)
        self.assertEqual(json.loads(paths.budget_file().read_text())["status"], "ok")

    def test_stuck_lock_does_not_hang(self) -> None:
        import fcntl
        snapshot = self._save(NOW)
        with open(paths.data_dir() / "budget.lock", "a") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            with mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
                started = time.monotonic()
                result = budget.update_budget(snapshot, NOW, Config(), changed=True)
                self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(result["status"], "unknown")

    def test_lock_timeout_does_not_return_a_stale_ok(self) -> None:
        import fcntl
        snapshot = self._save(NOW)
        stale = {"version": budget.SCHEMA_VERSION, "status": "ok", "observed_at": NOW - 3 * 3600,
                 "written_at": NOW - 3 * 3600, "windows": {}}
        paths.budget_file().write_text(json.dumps(stale))
        with open(paths.data_dir() / "budget.lock", "a") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            with mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
                result = budget.update_budget(snapshot, NOW, Config(), changed=True)
        self.assertEqual(result["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
