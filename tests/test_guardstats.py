"""Evaluation of the guard log: starts per decision, family and lage."""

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
              lage: object = "onpace", **extra: object) -> dict:
        entry = {"ts": self.now - days_ago * DAY, "session_id": "s", "toolUseId": f"t{time.monotonic_ns()}",
                 "family": family, "lage": lage, "subagent_type": SECRET, "decision": decision}
        entry.update(extra)
        return entry


class ReportTests(StatsTestCase):
    def test_counts_per_decision_family_lage_and_the_crossing(self) -> None:
        self.log(self.start(decision="none"), self.start(decision="none", family="haiku"),
                 self.start(decision="ask", family="opus", lage="ease"),
                 self.start(decision="hint", family="opus", lage="ease"),
                 self.start(decision="ask_unattended", family="opus", lage="limited"))
        data = guardstats.report(now=self.now)
        self.assertEqual(data["starts"], 5)
        self.assertEqual(data["decisions"], {"none": 2, "hint": 1, "ask": 1, "ask_unattended": 1, "unbekannt": 0})
        self.assertEqual(data["families"], {"haiku": 1, "opus": 3, "sonnet": 1})
        self.assertEqual(data["lagen"], {"ease": 2, "limited": 1, "onpace": 2})
        self.assertEqual(data["decision_by_family"]["none"], {"haiku": 1, "sonnet": 1})
        self.assertEqual(data["decision_by_family"]["ask"], {"opus": 1})
        self.assertNotIn("unbekannt", data["decision_by_family"])  # rows without starts are left out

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

    def test_lines_without_decision_are_unbekannt(self) -> None:
        old = self.start()
        del old["decision"]
        self.log(old, self.start(decision="bogus"), self.start(decision=None))
        data = guardstats.report(now=self.now)
        self.assertEqual(data["decisions"]["unbekannt"], 3)
        self.assertEqual(data["decision_by_family"]["unbekannt"], {"sonnet": 3})

    def test_missing_family_and_lage_are_unbekannt(self) -> None:
        self.log(self.start(family=None, lage=5))
        data = guardstats.report(now=self.now)
        self.assertEqual((data["families"], data["lagen"]), ({"unbekannt": 1}, {"unbekannt": 1}))

    def test_future_broken_and_foreign_lines_are_ignored(self) -> None:
        paths.guard_log_file().write_text("not json\n[1]\n")
        self.log(self.start(days_ago=-1), {"decision": "none"}, {"ts": "x", "decision": "none"}, self.start())
        self.assertEqual(guardstats.report(now=self.now)["starts"], 1)

    def test_without_log_everything_is_zero(self) -> None:
        data = guardstats.report(now=self.now)
        self.assertEqual((data["starts"], data["families"], data["lagen"], data["decision_by_family"]),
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

    def test_table_without_data_says_so(self) -> None:
        text = app.guard_stats_text(Config(language="de"), now=self.now)
        self.assertIn("Keine Starts", text)

    def test_json_export_carries_guard_stats_also_without_snapshot(self) -> None:
        self.log(self.start(decision="hint"))
        data = json.loads(app.export_json(Config(), self.now))
        self.assertEqual(data["guard_stats"], guardstats.report(now=self.now))
        self.assertEqual(data["guard_stats"]["decisions"]["hint"], 1)

    def test_detail_view_has_a_guard_section(self) -> None:
        for language, heading, empty in (("de", "Bremse", "Keine Starts"), ("en", "Guard", "No starts")):
            app.detail(config=Config(language=language), now=self.now)
            text = paths.detail_file().read_text(encoding="utf-8")
            self.assertIn(f"<h2>{heading}</h2>", text)
            self.assertIn(empty, text)
            self.assertNotIn("<table class=\"gs\">", text)
        self.log(self.start(decision="ask", family="opus"), self.start(decision="none", subagent_type=SECRET))
        app.detail(config=Config(language="de"), now=self.now)
        text = paths.detail_file().read_text(encoding="utf-8")
        self.assertIn("<table class=\"gs\">", text)
        self.assertIn("Rückfrage", text)
        self.assertNotIn(SECRET, text)
