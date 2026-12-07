"""Warning segment in the Claude Code statusline."""

from __future__ import annotations

import json
import time
from unittest import mock

from helpers import TempHomeTestCase, WEEK
from tokentempo import app, budget, paths
from tokentempo.config import Config
from tokentempo.model import Snapshot, Window

CHAIN = "printf chained"


def payload(used: float, resets: int) -> str:
    return json.dumps({"model": {"id": "x"}, "rate_limits": {"seven_day": {"used_percentage": used, "resets_at": resets}}})


class ChainedStatuslineTests(TempHomeTestCase):
    def run_at_half_week(self, used: float, **config: object) -> str:
        now = time.time()
        settings = dict(chain_statusline_command=CHAIN, language="de")
        settings.update(config)
        return app.handle_statusline(payload(used, int(now + WEEK / 2)), Config(**settings), now)

    def test_on_pace_leaves_the_chained_output_alone(self) -> None:
        self.assertEqual(self.run_at_half_week(45), "chained")  # forecast 90 %, factor 1.1

    def test_tight_with_brake(self) -> None:
        out = self.run_at_half_week(70)  # forecast 140 %
        self.assertTrue(out.startswith("chained · "), out)
        self.assertIn("▲ knapp, Bremse aktiv", out)
        self.assertIn("\x1b[31m", out)
        self.assertTrue(out.endswith("\x1b[0m"))

    def test_tight_without_brake(self) -> None:
        out = self.run_at_half_week(70, agent_guard_enabled=False)
        self.assertIn("↘ knapp", out)
        self.assertNotIn("Bremse", out)
        self.assertIn("\x1b[33m", out)

    def test_limited_comes_first(self) -> None:
        out = self.run_at_half_week(100)
        self.assertIn("■ Limit", out)
        self.assertIn("\x1b[1;31m", out)
        self.assertNotIn("knapp", out)

    def test_switched_off(self) -> None:
        self.assertEqual(self.run_at_half_week(100, statusline_warning=False), "chained")

    def test_broken_warning_keeps_the_statusline(self) -> None:
        with mock.patch("tokentempo.budget.warning", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_at_half_week(100), "chained")

    def test_unusable_limit_time_in_budget_file_keeps_the_line(self) -> None:
        now = time.time()
        config = Config(chain_statusline_command=CHAIN, language="de")
        line = payload(70, int(now + WEEK / 2))
        app.handle_statusline(line, config, now)
        saved = json.loads(paths.budget_file().read_text())
        tightest = saved["tightest"]
        self.assertIn("Limit ~", app.handle_statusline(line, config, now))
        for bad in (1e300, float("inf"), float("nan"), now - 60, now + 9 * 86400):
            with self.subTest(limit_at=bad):
                saved["windows"][tightest]["limit_at"] = bad
                paths.budget_file().write_text(json.dumps(saved))
                out = app.handle_statusline(line, config, now)
                self.assertIn("knapp", out)
                self.assertNotIn("Limit ~", out)

    def test_english(self) -> None:
        self.assertIn("▲ tight, brake on", self.run_at_half_week(70, language="en"))


class UnknownBudgetTests(TempHomeTestCase):
    def observed_minutes_ago(self, minutes: int, **config: object) -> str:
        now = time.time()
        observed = int(now - minutes * 60)
        app.save_snapshot(Snapshot(observed, "statusline",
                                   {"seven_day": Window("seven_day", 40, int(now + WEEK / 2))}), None)
        settings = dict(chain_statusline_command=CHAIN, language="de")
        settings.update(config)
        return app.handle_statusline("", Config(**settings), now)

    def test_unknown_for_more_than_an_hour(self) -> None:
        out = self.observed_minutes_ago(61)
        self.assertIn("? Budget", out)
        self.assertIn("\x1b[90m", out)

    def test_unknown_for_less_than_an_hour(self) -> None:
        self.assertEqual(self.observed_minutes_ago(45), "chained")

    def test_unknown_without_brake(self) -> None:
        self.assertEqual(self.observed_minutes_ago(61, agent_guard_enabled=False), "chained")

    def test_never_observed_shows_nothing(self) -> None:
        self.assertEqual(app.handle_statusline("", Config(chain_statusline_command=CHAIN)), "chained")
        self.assertIsNone(budget.warning(None, time.time(), Config()))
        self.assertIsNone(budget.warning({"version": 2, "status": "unknown"}, time.time(), Config()))


class OwnStatuslineTests(TempHomeTestCase):
    def test_segment_follows_the_own_display(self) -> None:
        now = time.time()
        out = app.handle_statusline(payload(70, int(now + WEEK / 2)), Config(language="de"), now)
        own, _, segment = out.partition(" · \x1b")
        self.assertIn("70 %", own)
        self.assertIn("▲ knapp, Bremse aktiv", segment)

    def test_on_pace_unchanged(self) -> None:
        now = time.time()
        out = app.handle_statusline(payload(45, int(now + WEEK / 2)), Config(language="de"), now)
        self.assertNotIn("\x1b", out)
        self.assertIn("45 %", out)


class LimitAtTests(TempHomeTestCase):
    """The tight segments carry the expected limit time of the tightest window."""

    def setUp(self) -> None:
        super().setUp()
        # Tuesday 2026-12-01 12:00 local time, fixed so the day logic cannot flake around midnight.
        self.now = time.mktime((2026, 12, 1, 12, 0, 0, 0, 0, -1))

    def run_statusline(self, used: float, **config: object) -> str:
        settings = dict(chain_statusline_command=CHAIN, language="de")
        settings.update(config)
        return app.handle_statusline(payload(used, int(self.now + WEEK / 2)), Config(**settings), self.now)

    def limit_at(self, used: float) -> float:
        state = budget.read_budget(self.now, Config())
        return state["windows"][state["tightest"]]["limit_at"]

    def test_today_shows_only_the_time(self) -> None:
        out = self.run_statusline(99)
        at = self.limit_at(99)
        self.assertEqual(time.localtime(at).tm_yday, time.localtime(self.now).tm_yday)
        self.assertIn(f"▲ knapp, Bremse aktiv · Limit ~{time.strftime('%H:%M', time.localtime(at))}", out)

    def test_other_day_shows_weekday_and_time(self) -> None:
        out = self.run_statusline(70)
        at = self.limit_at(70)
        self.assertNotEqual(time.localtime(at).tm_yday, time.localtime(self.now).tm_yday)
        weekday = "Mo,Di,Mi,Do,Fr,Sa,So".split(",")[time.localtime(at).tm_wday]
        self.assertIn(f"Limit ~{weekday} {time.strftime('%H:%M', time.localtime(at))}", out)

    def test_without_brake(self) -> None:
        out = self.run_statusline(70, agent_guard_enabled=False)
        self.assertIn("↘ knapp · Limit ~", out)

    def test_english(self) -> None:
        out = self.run_statusline(70, language="en")
        weekday = time.strftime("%a", time.localtime(self.limit_at(70)))
        self.assertIn(f"Limit ~{weekday} ", out)

    def test_without_limit_at_the_segment_stays(self) -> None:
        with mock.patch("tokentempo.app._limit_at_of", return_value=None):
            out = self.run_statusline(70)
        self.assertTrue(out.endswith("▲ knapp, Bremse aktiv\x1b[0m"), out)

    def test_limit_in_the_past_is_not_shown(self) -> None:
        state = {"tightest": "week", "windows": {"week": {"limit_at": int(self.now) - 60}}}
        self.assertIsNone(app._limit_at_of(state, self.now))

    def test_not_on_limited_or_unknown(self) -> None:
        with mock.patch("tokentempo.app._limit_at_of", return_value=self.now + 3600):
            out = self.run_statusline(100)
        self.assertIn("■ Limit", out)
        self.assertNotIn("Limit ~", out)
