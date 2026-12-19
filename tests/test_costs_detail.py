"""The costs report of the app: content, the 15-minute cache and the `costs` field of `json`."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest import mock

from helpers import DAY, TempHomeTestCase, response

from test_costs import write_lines
from tokentempo import app, costs, paths
from tokentempo.config import Config


def sample(now: float) -> dict:
    """A compact report with a main session and one subagent role."""
    return {"window_days": 7, "total_weighted": 180.0, "limit": 5,
            "main": {"weighted": 135.0, "families": {"opus": {"weighted": 90.0}, "sonnet": {"weighted": 45.0}}},
            "subagent": {"weighted": 45.0, "families": {"haiku": {"weighted": 45.0}}},
            "families": {"opus": {"weighted": 90.0}, "sonnet": {"weighted": 45.0}, "haiku": {"weighted": 45.0}},
            "features": [{"project": "/work/app", "feature": "feat-a", "kind": "feature", "weighted": 135.0},
                         {"project": "/work/app", "feature": "ohne Feature", "kind": "no_feature", "weighted": 45.0}],
            "features_total": 7, "features_omitted": 5,
            "roles": [{"role": "bauer", "family": "haiku", "agents": 1, "weighted": 45.0}],
            "roles_total": 1, "roles_omitted": 0}


class CostsDetailTests(TempHomeTestCase):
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

    def test_report_has_families_per_part(self) -> None:
        data = costs.report(now=self.now, roots=[self.root])
        self.assertEqual(sorted(data["main"]["families"]), ["opus", "sonnet"])
        self.assertEqual(list(data["subagent"]["families"]), ["haiku"])

    def test_report_names_the_feature_and_the_role(self) -> None:
        data = app.costs_detail(self.now)
        self.assertEqual(data["window_days"], 7)
        self.assertIn("/work/myapp", [row["project"] for row in data["features"]])

    def test_second_call_uses_the_cache(self) -> None:
        first = app.costs_detail(self.now)
        self.assertTrue(paths.costs_cache_file().exists())
        with mock.patch("tokentempo.costs.report", side_effect=AssertionError("read the logs again")):
            self.assertEqual(app.costs_detail(self.now), first)

    def test_old_cache_is_rebuilt(self) -> None:
        app.costs_detail(self.now)
        later = self.now + 16 * 60
        with mock.patch("tokentempo.costs.report", wraps=costs.report) as spy:
            app.costs_detail(later)
        self.assertEqual(spy.call_count, 1)

    def test_damaged_cache_is_rebuilt(self) -> None:
        paths.costs_cache_file().write_text("{not json")
        self.assertIsNotNone(app.costs_detail(self.now))
        saved = json.loads(paths.costs_cache_file().read_text())
        self.assertEqual(saved["saved_at"], int(self.now))

    def test_cache_holds_no_message_text(self) -> None:
        app.costs_detail(self.now)
        self.assertNotIn("geheimer", paths.costs_cache_file().read_text())

    def test_json_export_has_the_costs(self) -> None:
        data = json.loads(app.export_json(Config(app_costs=True), self.now))
        self.assertEqual(data["costs"], app.costs_detail(self.now))
        self.assertEqual(data["costs"]["window_days"], 7)
        self.assertEqual(sorted(data["costs"]["main"]["families"]), ["opus", "sonnet"])

    def test_json_export_without_costs_skips_the_report(self) -> None:
        with mock.patch("tokentempo.app.costs_detail") as spy:
            data = json.loads(app.export_json(Config(), self.now, costs=False))
        self.assertEqual(spy.call_count, 0)
        self.assertIn("costs", data)
        self.assertIsNone(data["costs"])

    def test_json_export_without_costs_keeps_every_other_key(self) -> None:
        with_costs = json.loads(app.export_json(Config(app_costs=True), self.now))
        without = json.loads(app.export_json(Config(app_costs=True), self.now, costs=False))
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

    def test_json_with_app_costs_has_the_costs(self) -> None:
        self.assertIsNotNone(json.loads(app.export_json(Config(app_costs=True), self.now))["costs"])

    def test_json_default_has_no_costs_and_skips_the_report(self) -> None:
        self.assertFalse(Config().app_costs)
        with mock.patch("tokentempo.app.costs_detail") as spy:
            data = json.loads(app.export_json(Config(), self.now))
        self.assertEqual(spy.call_count, 0)
        self.assertIn("costs", data)
        self.assertIsNone(data["costs"])

    def test_json_with_app_costs_and_costs_false_has_no_costs(self) -> None:
        with mock.patch("tokentempo.app.costs_detail") as spy:
            data = json.loads(app.export_json(Config(app_costs=True), self.now, costs=False))
        self.assertEqual(spy.call_count, 0)
        self.assertIsNone(data["costs"])

    def test_json_export_costs_is_null_when_the_report_fails(self) -> None:
        with mock.patch("tokentempo.costs.report", side_effect=OSError("unreadable")):
            data = json.loads(app.export_json(Config(app_costs=True), self.now))
        self.assertIn("costs", data)
        self.assertIsNone(data["costs"])
