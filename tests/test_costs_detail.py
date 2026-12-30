"""The costs report of the app: content, the 15-minute cache and the `costs` field of `json`."""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from unittest import mock

from helpers import DAY, WEEK, TempHomeTestCase, remember_claude_dir, response, save_config

from test_changes import T0, week_samples
from test_costs import write_lines, write_meta
from tokentempo import app, costs, metering, ownentries, paths, usagehours
from tokentempo.config import Config
from tokentempo.jsonio import write_json_atomic
from tokentempo.model import Snapshot, Window

HOUR = 3600


def detail(now: float, period: "tuple | None" = None) -> "dict | None":
    """The costs of the current period (the first of the pair `costs_detail` returns)."""
    return app.costs_detail(now, period)[0]


def sample(now: float) -> dict:
    """A compact report with a main session and one subagent role."""
    return {"window_days": 7, "total_weighted": 180.0, "limit": 5,
            "main": {"weighted": 135.0, "families": {"opus": {"weighted": 90.0}, "sonnet": {"weighted": 45.0}}},
            "subagent": {"weighted": 45.0, "families": {"haiku": {"weighted": 45.0}}},
            "families": {"opus": {"weighted": 90.0}, "sonnet": {"weighted": 45.0}, "haiku": {"weighted": 45.0}},
            "features": [{"project": "/work/app", "feature": "feat-a", "kind": "feature", "weighted": 135.0},
                         {"project": "/work/app", "feature": "ohne Feature", "kind": "no_feature", "weighted": 45.0}],
            "features_total": 7, "features_omitted": 5,
            "roles": [{"role": "builder", "family": "haiku", "agents": 1, "weighted": 45.0}],
            "roles_total": 1, "roles_omitted": 0}


class LogsTestCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = time.time()
        self.root = Path(self._tmp.name) / "logs"
        write_lines(self.root / "proj" / "s1.jsonl", [
            response(self.now - DAY, "m1", "claude-opus-5-5", cwd="/work/myapp"),
            response(self.now - DAY, "m2", "claude-sonnet-5-5", cwd="/work/myapp")])
        write_lines(self.root / "proj" / "s1" / "subagents" / "agent-a.jsonl",
                    [response(self.now - DAY, "a1", "claude-haiku-4-5", cwd="/work/myapp", sidechain=True)])
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root])
        patcher.start()
        self.addCleanup(patcher.stop)


class CostsDetailTests(LogsTestCase):
    def test_report_has_families_per_part(self) -> None:
        data = costs.report(now=self.now, roots=[self.root])
        self.assertEqual(sorted(data["main"]["families"]), ["opus", "sonnet"])
        self.assertEqual(list(data["subagent"]["families"]), ["haiku"])

    def test_report_names_the_feature_and_the_role(self) -> None:
        data = detail(self.now)
        self.assertEqual(data["window_days"], 7)
        self.assertIn("/work/myapp", [row["project"] for row in data["features"]])

    def test_second_call_uses_the_cache(self) -> None:
        first = detail(self.now)
        self.assertTrue(paths.costs_cache_file().exists())
        with mock.patch("tokentempo.costs.report_periods", side_effect=AssertionError("read the logs again")):
            self.assertEqual(detail(self.now), first)

    def test_old_cache_is_rebuilt(self) -> None:
        detail(self.now)
        later = self.now + 16 * 60
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            detail(later)
        self.assertEqual(spy.call_count, 1)

    def test_damaged_cache_is_rebuilt(self) -> None:
        paths.costs_cache_file().write_text("{not json")
        self.assertIsNotNone(detail(self.now))
        saved = json.loads(paths.costs_cache_file().read_text())
        self.assertEqual(saved["current"]["saved_at"], int(self.now))

    def test_cache_holds_no_message_text(self) -> None:
        detail(self.now)
        self.assertNotIn("geheimer", paths.costs_cache_file().read_text())

    def test_json_export_has_the_costs(self) -> None:
        data = json.loads(app.export_json(Config(), self.now))
        for added in ("projects", "projects_omitted_weighted"):  # from the usage per hour, not from the cache
            del data["costs"][added]
        self.assertEqual(data["costs"], detail(self.now))
        self.assertEqual(data["costs"]["window_days"], 7)
        self.assertEqual(sorted(data["costs"]["main"]["families"]), ["opus", "sonnet"])

    def test_json_export_without_costs_skips_the_report(self) -> None:
        with mock.patch("tokentempo.app.costs_detail") as spy:
            data = json.loads(app.export_json(Config(), self.now, costs=False))
        self.assertEqual(spy.call_count, 0)
        self.assertIn("costs", data)
        self.assertIsNone(data["costs"])

    def test_json_export_without_costs_keeps_every_other_key(self) -> None:
        with_costs = json.loads(app.export_json(Config(), self.now))
        without = json.loads(app.export_json(Config(), self.now, costs=False))
        self.assertEqual(list(without), list(with_costs))
        self.assertEqual({k: v for k, v in without.items() if k != "costs"},
                         {k: v for k, v in with_costs.items() if k != "costs"})
        self.assertEqual(without["version"], 2)

    def test_json_export_without_costs_writes_no_cache(self) -> None:
        cache = paths.costs_cache_file()
        if cache.exists():
            cache.unlink()
        app.export_json(Config(), self.now, costs=False)
        self.assertFalse(cache.exists())

    def test_json_default_has_the_costs(self) -> None:
        self.assertIsNotNone(json.loads(app.export_json(Config(), self.now))["costs"])

    def test_json_with_costs_false_has_no_costs_and_skips_the_report(self) -> None:
        with mock.patch("tokentempo.app.costs_detail") as spy:
            data = json.loads(app.export_json(Config(), self.now, costs=False))
        self.assertEqual(spy.call_count, 0)
        self.assertIsNone(data["costs"])

    def test_json_export_costs_is_null_when_the_report_fails(self) -> None:
        with mock.patch("tokentempo.costs.report_periods", side_effect=OSError("unreadable")):
            data = json.loads(app.export_json(Config(), self.now))
        self.assertIn("costs", data)
        self.assertIsNone(data["costs"])


class ForgottenWhileReadingTests(LogsTestCase):
    """A report that was still reading must not bring back what was removed meanwhile."""

    def during(self, action) -> "dict | None":
        real = costs.report_periods

        def report(*args, **kwargs):
            data = real(*args, **kwargs)
            action()
            return data

        with mock.patch.object(costs, "report_periods", report):
            return detail(self.now)

    def forget(self) -> None:
        save_config(Config(collect_names=False))
        self.assertEqual(app.forget_names()[0], 0)

    def cached(self) -> str:
        cache = paths.data_path() / "costs-cache.json"
        return cache.read_text() if cache.exists() else ""

    def test_forgetting_the_names_holds(self) -> None:
        for start in ("no cache", "an old cache"):
            with self.subTest(start):
                (paths.data_dir() / "costs-cache.json").unlink(missing_ok=True)
                if start == "an old cache":
                    detail(self.now - 3600)
                self.assertIsNotNone(self.during(self.forget), "the report is still shown")
                self.assertNotIn("myapp", self.cached())

    def test_forgetting_twice_holds(self) -> None:
        self.forget()
        self.during(self.forget)
        self.assertNotIn("myapp", self.cached())

    def test_the_next_report_is_cached_again(self) -> None:
        self.forget()
        detail(self.now)
        self.assertIn("myapp", self.cached())

    def test_a_marker_that_cannot_be_written_does_not_fail_the_command(self) -> None:
        detail(self.now)
        with mock.patch.object(app, "write_json_atomic", side_effect=OSError("disk full")):
            self.forget()
        self.assertEqual(self.cached(), "")

    def test_a_removed_data_folder_gets_no_cache(self) -> None:
        # Its own folder: the one of the other tests holds the logs too.
        environ = mock.patch.dict(os.environ, {"TOKENTEMPO_HOME": str(Path(self._tmp.name) / "data")})
        environ.start()
        self.addCleanup(environ.stop)
        for name, again in (("removed", False), ("removed and created again", True)):
            def remove(again: bool = again) -> None:
                shutil.rmtree(paths.data_path())
                if again:
                    paths.data_path().mkdir()

            with self.subTest(name):
                paths.data_dir()
                self.assertIsNotNone(self.during(remove))
                self.assertEqual(self.cached(), "")
                self.assertEqual(paths.data_path().exists(), again)


class ListLimitTests(LogsTestCase):
    """`json` carries up to `COSTS_DETAIL_LIMIT` rows per list and the weighted sum of what it leaves out."""

    def many(self, count: int) -> None:
        """`count` features and `count` roles with uneven weights (one to three responses each)."""
        records, agents = [], self.root / "proj" / "s2" / "subagents"
        for i in range(count):
            for k in range(i % 3 + 1):
                records.append(response(self.now - DAY, f"f{i}-{k}", "claude-opus-5-5", branch=f"b{i:03d}", cwd="/work/many"))
                write_lines(agents / f"agent-{i}-{k}.jsonl",
                            [response(self.now - DAY, f"r{i}-{k}", "claude-sonnet-5-5", sidechain=True)])
                write_meta(agents / f"agent-{i}-{k}.meta.json", f"role{i:03d}", "sonnet", f"toolu_{i}_{k}")
        write_lines(self.root / "proj" / "s2.jsonl", records)

    def full(self, period: "tuple | None" = None) -> dict:
        return costs.report(now=self.now, roots=[self.root], period=period)

    def test_the_limit_is_50(self) -> None:
        self.assertEqual(app.COSTS_DETAIL_LIMIT, 50)

    def test_more_than_the_limit_is_cut_and_the_weighted_sum_of_the_rest_is_given(self) -> None:
        self.many(app.COSTS_DETAIL_LIMIT + 10)
        data, full = detail(self.now), self.full()
        for name in ("features", "roles"):
            with self.subTest(list=name):
                self.assertEqual(len(data[name]), app.COSTS_DETAIL_LIMIT)
                self.assertEqual(data[f"{name}_omitted"], len(full[name]) - app.COSTS_DETAIL_LIMIT)
                self.assertGreater(data[f"{name}_omitted"], 0)
                rest = full[name][app.COSTS_DETAIL_LIMIT:]
                self.assertEqual(data[f"{name}_omitted_weighted"], round(sum(row["weighted"] for row in rest)))
                self.assertGreater(data[f"{name}_omitted_weighted"], 0)

    def test_up_to_the_limit_nothing_is_omitted(self) -> None:
        self.many(5)
        data = detail(self.now)
        for name in ("features", "roles"):
            with self.subTest(list=name):
                self.assertEqual((data[f"{name}_omitted"], data[f"{name}_omitted_weighted"]), (0, 0))

    def test_both_weeks_carry_the_fields(self) -> None:
        self.many(app.COSTS_DETAIL_LIMIT + 3)
        period = (int(self.now - 3 * DAY), int(self.now))
        write_lines(self.root / "proj" / "old.jsonl",
                    [response(self.now - 5 * DAY - i, f"o{i}", "claude-opus-5-5", branch=f"old{i:03d}")
                     for i in range(app.COSTS_DETAIL_LIMIT + 4)])
        current, previous = app.costs_detail(self.now, period)
        for data in (current, previous):
            self.assertIn("features_omitted_weighted", data)
            self.assertIn("roles_omitted_weighted", data)
        self.assertEqual(len(previous["features"]), app.COSTS_DETAIL_LIMIT)
        self.assertEqual(previous["features_omitted"], 4)
        self.assertEqual(previous["features_omitted_weighted"],
                         round(sum(f["weighted"] for f in self.full((period[0] - 7 * DAY, period[0]))["features"]
                                   [app.COSTS_DETAIL_LIMIT:])))

    def test_a_cache_entry_of_the_form_with_5_rows_is_rebuilt_for_both_weeks(self) -> None:
        period = (int(self.now - 3 * DAY), int(self.now))
        app.costs_detail(self.now, period)
        saved = json.loads(paths.costs_cache_file().read_text())
        for slot in ("current", "previous"):
            for key in ("features_omitted_weighted", "roles_omitted_weighted"):
                del saved[slot]["data"][key]
        paths.costs_cache_file().write_text(json.dumps(saved))
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            current, previous = app.costs_detail(self.now + 60, period)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(len(spy.call_args.args[0]), 2)
        for data in (current, previous):
            self.assertIn("features_omitted_weighted", data)

    def test_costs_command_and_tool_do_not_carry_the_fields(self) -> None:
        self.many(app.COSTS_DETAIL_LIMIT + 10)
        for data in (json.loads(app.costs_json(limit=5, now=self.now)), json.loads(app.costs_json(limit=0, now=self.now))):
            self.assertNotIn("features_omitted_weighted", data)
            self.assertNotIn("roles_omitted_weighted", data)
        from tokentempo import mcp
        result = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                             "params": {"name": "costs", "arguments": {"limit": 5}}})["result"]
        text = result["content"][0]["text"]
        self.assertNotIn("omitted_weighted", text)
        self.assertIn("features_omitted", text)


class WeekPeriodTests(LogsTestCase):
    """The costs of `json` count from the start of the week; the cache is keyed by that start."""

    def period(self, days: float = 3) -> tuple:
        return (int(self.now - days * DAY), int(self.now))

    def test_period_report_has_since_until_and_basis(self) -> None:
        since, until = self.period()
        data = detail(self.now, (since, until))
        self.assertEqual((data["since"], data["until"], data["basis"]), (since, until, "week"))
        self.assertEqual(data["window_days"], 3)

    def test_without_a_period_the_basis_is_last_7_days(self) -> None:
        data = detail(self.now)
        self.assertEqual((data["basis"], data["until"], data["window_days"]), ("last_7_days", int(self.now), 7))

    def test_the_sums_are_those_of_costs_report_for_the_same_period(self) -> None:
        period = self.period()
        data = detail(self.now, period)
        expected = costs.limited(costs.report(now=self.now, period=period), 5)
        self.assertEqual(data["total_weighted"], expected["total_weighted"])
        self.assertEqual(data["features"], expected["features"])

    def test_cache_is_valid_for_the_same_since(self) -> None:
        first = detail(self.now, self.period())
        with mock.patch("tokentempo.costs.report_periods", side_effect=AssertionError("read the logs again")):
            self.assertEqual(detail(self.now + 60, self.period()), first)

    def test_cache_is_rebuilt_for_another_since(self) -> None:
        detail(self.now, self.period(3))
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            data = detail(self.now + 60, self.period(2))
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(data["since"], int(self.now - 2 * DAY))

    def test_cache_of_the_week_is_not_used_for_the_rolling_days_and_back(self) -> None:
        detail(self.now, self.period())
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            self.assertEqual(detail(self.now + 60)["basis"], "last_7_days")
        self.assertEqual(spy.call_count, 1)

    def test_cache_of_the_old_form_without_key_is_rebuilt(self) -> None:
        paths.costs_cache_file().write_text(json.dumps({"saved_at": int(self.now), "data": sample(self.now)}))
        for period in (None, self.period()):
            with self.subTest(period=period), mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
                detail(self.now, period)
                self.assertEqual(spy.call_count, 1)
                paths.costs_cache_file().write_text(json.dumps({"saved_at": int(self.now), "data": sample(self.now)}))

    def test_an_invalid_period_gives_no_section(self) -> None:
        self.assertIsNone(detail(self.now, (int(self.now), int(self.now))))


class PreviousWeekTests(LogsTestCase):
    """`costs_detail` gives the current period and the week before it, from one pass over the logs, cached per week."""

    def setUp(self) -> None:
        super().setUp()
        write_lines(self.root / "proj" / "old.jsonl", [
            response(self.now - 5 * DAY, "o1", "claude-opus-5-5", branch="last-week"),
            response(self.now - 3 * DAY, "o2", "claude-opus-5-5", branch="on-start"),
            response(self.now - 3 * DAY - 1, "o3", "claude-opus-5-5", branch="just-before")])
        self.period = (int(self.now - 3 * DAY), int(self.now))
        self.week = 7 * DAY

    def pair(self, now: "float | None" = None, period: "tuple | None" = None) -> tuple:
        return app.costs_detail(self.now if now is None else now, period or self.period)

    def branches(self, data: dict) -> set:
        return {f["feature"] for f in data["features"]}

    def test_the_previous_week_is_the_seven_days_before_the_start(self) -> None:
        current, previous = self.pair()
        self.assertEqual((previous["since"], previous["until"], previous["basis"], previous["window_days"]),
                         (self.period[0] - self.week, self.period[0], "week", 7))
        self.assertEqual((current["since"], current["until"]), self.period)

    def test_an_entry_on_the_start_is_only_in_the_current_week_and_one_second_before_only_in_the_previous(self) -> None:
        current, previous = self.pair()
        self.assertIn("on-start", self.branches(current))
        self.assertNotIn("on-start", self.branches(previous))
        self.assertIn("just-before", self.branches(previous))
        self.assertNotIn("just-before", self.branches(current))

    def test_the_sums_are_those_of_the_single_reports(self) -> None:
        current, previous = self.pair()
        previous_period = (self.period[0] - self.week, self.period[0])
        self.assertEqual(current["total_weighted"], costs.limited(costs.report(now=self.now, period=self.period), 5)["total_weighted"])
        self.assertEqual(previous["total_weighted"],
                         costs.limited(costs.report(now=self.now, period=previous_period), 5)["total_weighted"])

    def test_files_and_generated_at_are_the_same_in_both(self) -> None:
        current, previous = self.pair()
        self.assertEqual((current["files"], current["generated_at"]), (previous["files"], previous["generated_at"]))

    def test_without_a_period_there_is_no_previous_week(self) -> None:
        current, previous = app.costs_detail(self.now)
        self.assertEqual(current["basis"], "last_7_days")
        self.assertIsNone(previous)

    def test_a_cold_cache_reads_every_log_file_once(self) -> None:
        reads: dict = {}
        real = costs.sessionlogs.iter_usage

        def counting(path: Path):
            reads[path] = reads.get(path, 0) + 1
            return real(path)
        with mock.patch("tokentempo.sessionlogs.iter_usage", counting):
            self.pair()
        self.assertTrue(reads)
        self.assertEqual(max(reads.values()), 1)

    def test_the_previous_week_is_not_read_again_for_the_same_since_even_after_15_minutes(self) -> None:
        first = self.pair()
        later = self.now + 16 * 60
        period = (self.period[0], int(later))
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            second = self.pair(later, period)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(spy.call_args.args[0], [period])
        self.assertEqual(second[1], first[1])
        self.assertEqual(second[0]["until"], int(later))

    def test_the_current_week_is_valid_for_15_minutes_and_the_same_since(self) -> None:
        first = self.pair()
        with mock.patch("tokentempo.costs.report_periods", side_effect=AssertionError("read the logs again")):
            self.assertEqual(self.pair(self.now + 60, (self.period[0], int(self.now) + 60)), first)

    def test_another_start_rebuilds_both(self) -> None:
        self.pair()
        period = (self.period[0] + DAY, int(self.now))
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            current, previous = self.pair(self.now + 60, period)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(len(spy.call_args.args[0]), 2)
        self.assertEqual((current["since"], previous["since"]), (period[0], period[0] - self.week))

    def test_the_old_cache_form_is_rebuilt_without_an_error(self) -> None:
        paths.costs_cache_file().write_text(json.dumps({"saved_at": int(self.now), "since": self.period[0],
                                                        "data": sample(self.now)}))
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            current, previous = self.pair()
        self.assertEqual(len(spy.call_args.args[0]), 2)
        self.assertIsNotNone(previous)
        self.assertEqual(current["since"], self.period[0])

    def test_the_rolling_days_and_a_week_do_not_share_a_cache(self) -> None:
        self.pair()
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            self.assertEqual(app.costs_detail(self.now + 60)[0]["basis"], "last_7_days")
        self.assertEqual(spy.call_count, 1)

    def test_an_invalid_current_period_keeps_the_previous_week(self) -> None:
        current, previous = app.costs_detail(self.now, (int(self.now), int(self.now)))
        self.assertIsNone(current)
        self.assertEqual(previous["until"], int(self.now))

    def test_a_failing_report_gives_nothing(self) -> None:
        with mock.patch("tokentempo.costs.report_periods", side_effect=OSError("unreadable")):
            self.assertEqual(self.pair(), (None, None))


class CacheSourceTests(LogsTestCase):
    """A cache entry counts for the log folders it was computed from, and only for those."""

    def setUp(self) -> None:
        super().setUp()
        self.period = (int(self.now - 3 * DAY), int(self.now))
        self.other = Path(self._tmp.name) / "drive"
        write_lines(self.other / "proj" / "s2.jsonl",
                    [response(self.now - 5 * DAY, "d1", "claude-opus-5-5", branch="on-drive", cwd="/work/myapp")])
        self.roots = [self.root]
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", side_effect=lambda: list(self.roots))
        patcher.start()
        self.addCleanup(patcher.stop)

    def previous_branches(self) -> set:
        return {row["feature"] for row in app.costs_detail(self.now, self.period)[1]["features"]}

    def saved(self) -> dict:
        return json.loads(paths.costs_cache_file().read_text())

    def test_the_entries_name_the_resolved_folders_sorted(self) -> None:
        link = Path(self._tmp.name) / "a-link"
        link.symlink_to(self.other, target_is_directory=True)
        self.roots = [self.root, link]
        current, previous = app.costs_detail(self.now, self.period)
        expected = sorted([str(self.root.resolve()), str(self.other.resolve())])
        self.assertEqual([self.saved()[slot]["roots"] for slot in ("current", "previous")], [expected, expected])
        self.assertNotIn("roots", current)
        self.assertNotIn("roots", previous)

    def test_the_same_folders_in_another_order_use_the_cache(self) -> None:
        self.roots = [self.root, self.other]
        app.costs_detail(self.now, self.period)
        self.roots = [self.other, self.root]
        with mock.patch("tokentempo.costs.report_periods", side_effect=AssertionError("read the logs again")):
            app.costs_detail(self.now + 60, self.period)

    def test_a_folder_that_was_missing_counts_when_it_is_back(self) -> None:
        self.assertNotIn("on-drive", self.previous_branches())
        self.roots = [self.root, self.other]
        self.assertIn("on-drive", self.previous_branches())

    def test_a_folder_that_is_gone_no_longer_counts(self) -> None:
        self.roots = [self.root, self.other]
        self.assertIn("on-drive", self.previous_branches())
        self.roots = [self.root]
        self.assertNotIn("on-drive", self.previous_branches())

    def test_an_entry_without_the_folders_is_computed_once_more(self) -> None:
        app.costs_detail(self.now, self.period)
        saved = self.saved()
        for slot in ("current", "previous"):
            del saved[slot]["roots"]
        paths.costs_cache_file().write_text(json.dumps(saved))
        with mock.patch("tokentempo.costs.report_periods", wraps=costs.report_periods) as spy:
            app.costs_detail(self.now + 60, self.period)
            app.costs_detail(self.now + 120, self.period)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(len(spy.call_args.args[0]), 2)

    def test_folders_that_change_while_reading_are_shown_but_not_saved(self) -> None:
        self.roots = [self.root, self.other]
        real = costs.report_periods

        def unplug(*args, **kwargs):
            reports = real(*args, **kwargs)
            self.roots = [self.root]
            return reports

        with mock.patch("tokentempo.costs.report_periods", side_effect=unplug):
            current, previous = app.costs_detail(self.now, self.period)
        self.assertIsNotNone(current)
        self.assertIsNotNone(previous)
        self.assertFalse(paths.costs_cache_file().exists())

    def lock(self, folder: Path) -> None:
        folder.chmod(0)  # still there, as for a background process macOS refuses an external drive
        self.addCleanup(folder.chmod, 0o755)

    def test_a_folder_that_may_not_be_listed_is_left_out_until_it_can(self) -> None:
        remember_claude_dir(str(self.other))
        self.roots = [self.root, self.other]
        self.lock(self.other)
        self.assertNotIn("on-drive", self.previous_branches())
        self.assertEqual(self.saved()["previous"]["roots"], [str(self.root.resolve())])
        with mock.patch("tokentempo.costs.report_periods", side_effect=AssertionError("read the logs again")):
            self.assertNotIn("on-drive", self.previous_branches())
        self.other.chmod(0o755)
        self.assertIn("on-drive", self.previous_branches())

    def test_a_folder_locked_or_unlocked_while_reading_gives_nothing_to_keep(self) -> None:
        self.roots = [self.root, self.other]
        real = costs.report_periods
        for before, during in ((0o755, 0), (0, 0o755)):
            def change(*args, **kwargs):
                reports = real(*args, **kwargs)
                self.other.chmod(during)
                return reports

            with self.subTest(before=before, during=during), \
                    mock.patch("tokentempo.costs.report_periods", side_effect=change):
                self.other.chmod(before)
                self.addCleanup(self.other.chmod, 0o755)
                self.assertIsNotNone(app.costs_detail(self.now, self.period)[1])
                self.assertFalse(paths.costs_cache_file().exists())

    def test_a_folder_name_with_bytes_that_are_no_text_is_cached(self) -> None:
        self.roots = [self.root, Path(self._tmp.name) / "drive-\udcff"]
        # macOS takes no such name, so the folder cannot be made; it counts as one that can be listed.
        with mock.patch("tokentempo.paths.listable", return_value=True):
            self.assertIsNotNone(app.costs_detail(self.now, self.period)[1])
            with mock.patch("tokentempo.costs.report_periods", side_effect=AssertionError("read the logs again")):
                self.assertIsNotNone(app.costs_detail(self.now + 60, self.period)[1])


class ProjectsTests(TempHomeTestCase):
    """`costs.projects` and `costs_previous.projects`: the week's points per project, from the usage per hour.

    Two weeks of measurement, the running one from `T0 + WEEK` on; now is 100 hours into it.
    """

    START = T0 + WEEK
    NOW = float(T0 + WEEK + 100 * HOUR)

    def setUp(self) -> None:
        super().setUp()
        self.gains = [0.0] * 336
        app.save_snapshot(Snapshot(int(self.NOW), "statusline",
                                   {"seven_day": Window("seven_day", 45, self.START + WEEK)}), None)

    def gain(self, first: int, hours: int, points: float) -> None:
        """`points` per hour from hour `first` of the running week on (negative: the week before)."""
        for hour in range(168 + first, 168 + first + hours):
            self.gains[hour] = points

    def store(self, rows: list) -> None:
        """`rows` are (hour of the running week, project, millions of tokens[, speed])."""
        with closing(usagehours._open()) as conn:
            conn.executemany("INSERT INTO samples (observed_at, window, used_pct, resets_at, source) "
                             "VALUES (?, 'seven_day', ?, ?, 'statusline')", week_samples(self.gains))
            texts = {t for row in rows for t in (row[1], row[3] if len(row) > 3 else None) if t}
            conn.executemany("INSERT OR IGNORE INTO names (text) VALUES (?)", [(t,) for t in texts])
            number = dict(conn.execute("SELECT text, id FROM names"))
            conn.executemany(
                "INSERT INTO usage_hours (hour, project, speed, input_tokens, output_tokens, cache_creation_tokens, "
                "cache_read_tokens) VALUES (?, ?, ?, ?, 0, 0, 0)",
                [(self.START + row[0] * HOUR, number.get(row[1]),
                  number.get(row[3]) if len(row) > 3 else None, round(row[2] * 1e6)) for row in rows])
            conn.execute("INSERT INTO harvest VALUES (1, ?, ?)", (int(self.NOW), T0))

    def export(self, **kw: object) -> dict:
        return json.loads(app.export_json(Config(**kw), self.NOW))

    def projects(self, **kw: object) -> "dict | None":
        rows = self.export(**kw)["costs"]["projects"]
        return None if rows is None else {r["project"]: r["points"] for r in rows}

    def found(self, start: int, end: int) -> None:
        write_json_atomic(paths.session_history_file(), {"detected": [
            {"start": self.START + start * HOUR, "end": self.START + end * HOUR, "factor": 2.0, "running": True}]})

    def two_tariffs(self) -> None:
        self.gain(1, 10, 3.0)
        self.gain(20, 10, 1.5)
        self.store([(h, "a", 12) for h in range(1, 11)] + [(h, "b", 6) for h in range(1, 11)]
                   + [(h, "a", 6) for h in range(20, 30)] + [(h, "b", 12) for h in range(20, 30)])

    def test_a_finding_splits_the_week(self) -> None:
        self.two_tariffs()
        self.found(20, 30)
        self.assertEqual(self.projects(), {"a": 25, "b": 20})

    def test_an_announced_period_splits_the_week(self) -> None:
        self.two_tariffs()
        period = metering.Period(self.START + 20 * HOUR, self.START + 30 * HOUR, 0.5)
        with mock.patch("tokentempo.metering.ANNOUNCED", (period,)):
            self.assertEqual(self.projects(), {"a": 25, "b": 20})
            self.assertEqual(self.projects(announced_periods=False), {"a": 22.5, "b": 22.5})

    def test_an_own_entry_splits_the_week(self) -> None:
        self.two_tariffs()
        ownentries.add(ownentries.Entry(self.START + 20 * HOUR, self.START + 30 * HOUR, 0.5))
        self.assertEqual(self.projects(), {"a": 25, "b": 20})

    def test_a_finding_that_is_not_reported_still_splits(self) -> None:
        # A percent brought another amount of tokens there, whether or not the user wants to read about it.
        self.two_tariffs()
        self.found(20, 30)
        ownentries.add(ownentries.Entry(self.START + 20 * HOUR, self.START + 30 * HOUR, None, True))
        self.assertEqual(self.projects(), {"a": 25, "b": 20})

    def test_with_detection_off_a_finding_does_not_split(self) -> None:
        self.two_tariffs()
        self.found(20, 30)
        self.assertEqual(self.projects(detected_periods=False), {"a": 22.5, "b": 22.5})

    def test_the_rows_have_their_fields_and_fast_mode_gets_no_points(self) -> None:
        self.gain(1, 10, 2.0)
        self.store([(1, "a", 3), (2, "b", 1), (3, "b", 100, "fast")])
        costs_ = self.export()["costs"]
        self.assertEqual(costs_["projects"], [
            {"project": "b", "weighted": 101_000_000, "points": 5.0, "estimate": True},
            {"project": "a", "weighted": 3_000_000, "points": 15.0, "estimate": True}])
        self.assertEqual(costs_["projects_omitted_weighted"], 0)

    def test_the_week_before_has_its_own(self) -> None:
        self.gain(-100, 10, 2.0)
        self.gain(1, 10, 4.0)
        self.store([(-100, "old", 5), (-99, "old", 5), (1, "new", 7)])
        data = self.export()
        self.assertEqual([(r["project"], r["weighted"], r["points"]) for r in data["costs_previous"]["projects"]],
                         [("old", 10_000_000, 20.0)])
        self.assertEqual([(r["project"], r["points"]) for r in data["costs"]["projects"]], [("new", 40.0)])

    def test_in_the_first_hour_after_a_reset_the_week_before_ends_at_the_reset(self) -> None:
        self.gain(-100, 10, 2.0)
        self.store([(-100, "old", 5), (0, "new", 7)])
        now = self.START + 600.0
        rows = usagehours.project_usage([(self.START, now), (self.START - WEEK, self.START)], now, (), Config())
        self.assertEqual([[row[0] for row in found] for found in rows], [["new"], ["old"]])

    def test_under_ten_points_a_project_has_tokens_but_no_points(self) -> None:
        self.gain(1, 9, 1.0)
        self.store([(1, "a", 3)])
        self.assertEqual(self.projects(), {"a": None})

    def test_rows_without_a_name_come_together_and_only_such_rows_give_no_list(self) -> None:
        self.gain(1, 10, 2.0)
        self.store([(1, None, 1), (2, None, 1), (3, "a", 2)])
        self.assertEqual(self.projects(), {None: 10, "a": 10})
        with closing(sqlite3.connect(str(paths.database_file()))) as conn, conn:
            conn.execute("UPDATE usage_hours SET project = NULL")
        data = self.export()["costs"]
        self.assertIsNone(data["projects"])
        self.assertEqual(data["projects_omitted_weighted"], 0)

    def test_names_carry_no_control_or_bidi_character(self) -> None:
        self.gain(1, 10, 2.0)
        self.store([(1, "<img onerror>\u202e\x1b'; DROP", 1)])
        self.assertEqual(list(self.projects()), ["<img onerror>??'; DROP"])

    def test_all_points_of_a_week_with_a_finding_and_a_tariff_change_are_shared_out(self) -> None:
        self.gain(1, 10, 3.0)
        self.gain(20, 10, 1.5)
        self.gain(40, 7, 0.7)
        self.found(20, 30)
        self.store([(h, f"p{i:02d}", 1 + i * (h % 3)) for h in (1, 5, 22, 41, 44) for i in range(60)])
        period = metering.Period(self.START + 40 * HOUR, self.START + 50 * HOUR, 0.5)
        with mock.patch("tokentempo.metering.ANNOUNCED", (period,)):
            (full,) = usagehours.project_usage([(self.START, self.NOW)], self.NOW,
                                               app.effective_periods(Config(), self.NOW).converting, Config())
            data = self.export()["costs"]
        self.assertEqual(len(full), 60)
        self.assertAlmostEqual(sum(row[2] for row in full), 30 + 15 + 4.9)
        self.assertEqual(len(data["projects"]), app.COSTS_DETAIL_LIMIT)
        self.assertEqual([r["project"] for r in data["projects"]], [row[0] for row in full[:50]])
        self.assertEqual(data["projects_omitted_weighted"], round(sum(row[1] for row in full[50:])))
        self.assertGreater(data["projects_omitted_weighted"], 0)

    def test_nothing_of_it_is_cached_or_computed_without_costs(self) -> None:
        self.gain(1, 10, 2.0)
        self.store([(1, "a", 1)])
        self.export()
        self.assertNotIn('"projects"', paths.costs_cache_file().read_text())
        with mock.patch("tokentempo.usagehours.project_usage") as spy:
            data = json.loads(app.export_json(Config(), self.NOW, costs=False))
        self.assertEqual(spy.call_count, 0)
        self.assertIsNone(data["costs"])
        self.assertNotIn('"projects_omitted_weighted"', app.costs_json(now=self.NOW))

    def test_an_empty_table_gives_no_list(self) -> None:
        self.store([])
        self.assertIsNone(self.projects())

    def test_without_a_history_file_none_is_made(self) -> None:
        paths.state_file().unlink()
        with mock.patch("sys.stderr", new_callable=io.StringIO) as warnings:
            data = self.export()
        self.assertEqual(warnings.getvalue(), "")
        self.assertIsNone(data["costs"]["projects"])
        self.assertFalse(paths.database_file().exists())

    def test_a_damaged_database_does_not_stop_json(self) -> None:
        paths.state_file().unlink()  # without a state nothing before this reads the database
        paths.database_file().write_bytes(b"not a database" * 100)
        self.assertIsNone(self.export()["costs"]["projects"])

    def test_a_locked_database_does_not_stop_json(self) -> None:
        self.store([(1, "a", 1)])
        paths.state_file().unlink()
        with closing(sqlite3.connect(str(paths.database_file()), isolation_level=None)) as other:
            other.execute("BEGIN EXCLUSIVE")
            started = time.monotonic()
            self.assertIsNone(self.export()["costs"]["projects"])
            self.assertLess(time.monotonic() - started, 4)
