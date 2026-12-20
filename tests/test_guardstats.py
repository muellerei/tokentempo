"""Evaluation of the guard log: starts per decision, family and level."""

from __future__ import annotations

import json
import time

from helpers import DAY, SECRET, TempHomeTestCase

from tokentempo import app, costs, guard, guardstats, paths
from tokentempo.config import Config
from tokentempo.i18n import Translator


class StatsTestCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = time.time()

    def log(self, *entries: dict) -> None:
        with paths.guard_log_file().open("a", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(json.dumps(entry) + "\n")

    def start(self, days_ago: float = 1, decision: object = "none", family: object = "sonnet",
              level: object = "onpace", **extra: object) -> dict:
        entry = {"ts": self.now - days_ago * DAY, "session_id": "s", "toolUseId": f"t{time.monotonic_ns()}",
                 "family": family, "level": level, "subagent_type": SECRET, "decision": decision}
        entry.update(extra)
        return entry


class ReportTests(StatsTestCase):
    def test_counts_per_decision_family_level_and_the_crossing(self) -> None:
        self.log(self.start(decision="none"), self.start(decision="none", family="haiku"),
                 self.start(decision="ask", family="opus", level="ease"),
                 self.start(decision="hint", family="opus", level="ease"),
                 self.start(decision="ask_unattended", family="opus", level="limited"))
        data = guardstats.report(now=self.now)
        self.assertEqual(data["starts"], 5)
        self.assertEqual(data["decisions"], {"none": 2, "hint": 1, "ask": 1, "ask_unattended": 1, "missing": 0})
        self.assertEqual(data["families"], {"haiku": 1, "opus": 3, "sonnet": 1})
        self.assertEqual(data["levels"], {"ease": 2, "limited": 1, "onpace": 2})
        self.assertEqual(data["decision_by_family"]["none"], {"haiku": 1, "sonnet": 1})
        self.assertEqual(data["decision_by_family"]["ask"], {"opus": 1})
        self.assertNotIn("missing", data["decision_by_family"])  # rows without starts are left out

    def test_window_default_seven_days(self) -> None:
        self.log(self.start(days_ago=6.5), self.start(days_ago=7.5))
        self.assertEqual(guardstats.report(now=self.now)["starts"], 1)
        data = guardstats.report(now=self.now, days=35)
        self.assertEqual((data["starts"], data["window_days"]), (2, 35))

    def test_oldest_ts_is_the_oldest_counted_line_in_the_window(self) -> None:
        older, newer = self.start(days_ago=5), self.start(days_ago=1)
        self.log(older, self.start(days_ago=9), newer)
        self.assertEqual(guardstats.report(now=self.now)["oldest_ts"], older["ts"])
        self.assertEqual(guardstats.report(now=self.now, days=35)["oldest_ts"], self.now - 9 * 86400)

    def test_oldest_ts_is_null_without_starts(self) -> None:
        self.assertIsNone(guardstats.report(now=self.now)["oldest_ts"])

    def test_lines_without_decision_are_missing(self) -> None:
        old = self.start()
        del old["decision"]
        self.log(old, self.start(decision="bogus"), self.start(decision=None))
        data = guardstats.report(now=self.now)
        self.assertEqual(data["decisions"]["missing"], 3)
        self.assertEqual(data["decision_by_family"]["missing"], {"sonnet": 3})

    def test_missing_family_and_level_are_missing(self) -> None:
        self.log(self.start(family=None, level=5))
        data = guardstats.report(now=self.now)
        self.assertEqual((data["families"], data["levels"]), ({"missing": 1}, {"missing": 1}))

    def test_future_broken_and_foreign_lines_are_ignored(self) -> None:
        paths.guard_log_file().write_text("not json\n[1]\n")
        self.log(self.start(days_ago=-1), {"decision": "none"}, {"ts": "x", "decision": "none"}, self.start())
        self.assertEqual(guardstats.report(now=self.now)["starts"], 1)

    def test_without_log_everything_is_zero(self) -> None:
        data = guardstats.report(now=self.now)
        self.assertEqual((data["starts"], data["families"], data["levels"], data["decision_by_family"]),
                         (0, {}, {}, {}))
        self.assertEqual(sum(data["decisions"].values()), 0)

    def test_only_four_fields_are_read(self) -> None:
        self.log(self.start(), self.start(session_id=SECRET, model=SECRET))
        self.assertNotIn(SECRET, json.dumps(guardstats.report(now=self.now)))
        self.assertNotIn(SECRET, guardstats.format_table(guardstats.report(now=self.now), Translator("de")))

    def test_days_are_validated_centrally(self) -> None:
        for bad in (0, -1, 36, True, "7", float("nan")):
            with self.assertRaises(ValueError, msg=repr(bad)):
                guardstats.report(now=self.now, days=bad)  # type: ignore[arg-type]
        self.assertEqual(guardstats.report(now=self.now, days=35)["window_days"], 35)
        self.assertEqual(guard.LOG_KEEP_DAYS, guardstats.MAX_DAYS)
        with self.assertRaises(ValueError):
            costs.check_days(3651)
        self.assertEqual(costs.check_days(3650), 3650)


class PeriodTests(StatsTestCase):
    """A period from start to end counts half open (`start <= ts < end`); `days` keeps its filter."""

    def test_the_start_counts_and_the_end_does_not(self) -> None:
        start = int(self.now) - 5 * DAY
        self.log({**self.start(), "ts": start - 1}, {**self.start(), "ts": start},
                 {**self.start(), "ts": start + DAY}, {**self.start(), "ts": start + 2 * DAY})
        data = guardstats.report(self.now, period=(start, start + 2 * DAY))
        self.assertEqual(data["starts"], 2)
        self.assertEqual(data["oldest_ts"], start)
        self.assertEqual(guardstats.report(self.now, period=(start - 1, start + 2 * DAY))["starts"], 3)

    def test_an_entry_on_the_boundary_counts_only_in_the_later_of_two_periods(self) -> None:
        edge = int(self.now) - 3 * DAY
        self.log({**self.start(), "ts": edge - 1}, {**self.start(), "ts": edge})
        earlier = guardstats.report(self.now, period=(edge - 7 * DAY, edge))
        later = guardstats.report(self.now, period=(edge, int(self.now)))
        self.assertEqual((earlier["starts"], earlier["oldest_ts"]), (1, edge - 1))
        self.assertEqual((later["starts"], later["oldest_ts"]), (1, edge))

    def test_window_days_is_the_length_of_the_period(self) -> None:
        start = int(self.now) - 5 * DAY
        self.assertEqual(guardstats.report(self.now, period=(start, start + 3.5 * DAY))["window_days"], 3.5)

    def test_an_invalid_period_raises(self) -> None:
        for period in ((5, 5), (6, 5), (True, 5), (None, 5)):
            with self.subTest(period=period), self.assertRaises(ValueError):
                guardstats.report(self.now, period=period)

    def test_days_still_counts_an_entry_in_the_future_never_and_the_end_inclusive(self) -> None:
        self.log({**self.start(), "ts": self.now}, {**self.start(), "ts": self.now + 5})
        self.assertEqual(guardstats.report(now=self.now)["starts"], 1)


class AppOutputTests(StatsTestCase):
    def test_json_is_the_report_and_validates(self) -> None:
        self.log(self.start())
        self.assertEqual(json.loads(app.guard_stats_json(now=self.now)), guardstats.report(now=self.now))
        with self.assertRaises(ValueError):
            app.guard_stats_json(days=36, now=self.now)

    def test_table_in_both_languages(self) -> None:
        self.log(self.start(decision="ask", family="opus"), self.start(decision="none"))
        for language, word in (("de", "Rückfrage"), ("en", "question")):
            text = guardstats.format_table(guardstats.report(now=self.now), Translator(language))
            self.assertIn(word, text)
            self.assertIn("opus", text)
            self.assertNotIn("\u2014", text)

    def test_title_and_empty_line_are_whole_sentences(self) -> None:
        titles = {"de": {(1, 7): "Bremse: 1 Subagent-Start in den letzten 7 Tagen",
                         (2, 7): "Bremse: 2 Subagent-Starts in den letzten 7 Tagen",
                         (0, 7): "Bremse: 0 Subagent-Starts in den letzten 7 Tagen",
                         (1, 1): "Bremse: 1 Subagent-Start in den letzten 24 Stunden",
                         (2, 1): "Bremse: 2 Subagent-Starts in den letzten 24 Stunden",
                         (1, 0.5): "Bremse: 1 Subagent-Start in den letzten 0,5 Tagen"},
                  "en": {(1, 7): "Guard: 1 subagent start in the last 7 days",
                         (2, 7): "Guard: 2 subagent starts in the last 7 days",
                         (0, 7): "Guard: 0 subagent starts in the last 7 days",
                         (1, 1): "Guard: 1 subagent start in the last 24 hours",
                         (2, 1): "Guard: 2 subagent starts in the last 24 hours",
                         (1, 0.5): "Guard: 1 subagent start in the last 0.5 days"}}
        empty = {"de": {7: "Keine Starts in den letzten 7 Tagen protokolliert.",
                        1: "Keine Starts in den letzten 24 Stunden protokolliert."},
                 "en": {7: "No starts logged in the last 7 days.", 1: "No starts logged in the last 24 hours."}}
        for language, cases in titles.items():
            t = Translator(language)
            for (count, days), expected in cases.items():
                paths.guard_log_file().unlink(missing_ok=True)
                self.log(*[self.start(days_ago=0.1) for _ in range(count)])
                data = guardstats.report(now=self.now, days=days)
                self.assertEqual(guardstats.guard_title(t, data), expected)
                self.assertEqual(guardstats.format_table(data, t).splitlines()[0], expected)
            paths.guard_log_file().unlink(missing_ok=True)
            for days, expected in empty[language].items():
                text = guardstats.format_table(guardstats.report(now=self.now, days=days), t)
                self.assertEqual(text.splitlines()[-1], expected)

    def test_table_without_data_says_so(self) -> None:
        text = app.guard_stats_text(Config(language="de"), now=self.now)
        self.assertIn("Keine Starts", text)

    def test_json_export_carries_guard_stats_also_without_snapshot(self) -> None:
        self.log(self.start(decision="hint"))
        data = json.loads(app.export_json(Config(), self.now))
        self.assertEqual(data["guard_stats"], {**guardstats.report(now=self.now), "since": int(self.now - 7 * DAY),
                                               "until": int(self.now), "basis": "last_7_days"})
        self.assertEqual(data["guard_stats"]["decisions"]["hint"], 1)
