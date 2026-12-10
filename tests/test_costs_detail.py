"""Section "Kosten" of the detail view: content, escaping, empty state and the cache."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest import mock

from helpers import DAY, TempHomeTestCase, response

from test_costs import write_lines
from tokentempo import app, costs, paths
from tokentempo.config import Config
from tokentempo.i18n import Translator
from tokentempo.render import costs_section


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


class SectionTests(TempHomeTestCase):
    def test_mix_features_and_roles(self) -> None:
        text = costs_section(Translator("de"), sample(time.time()))
        self.assertIn("Hauptsitzung", text)
        self.assertIn("Subagenten", text)
        self.assertIn("67 %", text)        # opus 90 of 135 in the main session
        self.assertIn("100 %", text)       # haiku is all of the subagents
        self.assertIn("app / feat-a", text)  # only the last folder of the project
        self.assertNotIn("/work/app", text)
        self.assertIn("ohne Feature", text)
        self.assertIn("bauer", text)
        self.assertIn("+5 weitere", text)

    def test_english(self) -> None:
        text = costs_section(Translator("en"), sample(time.time()))
        self.assertIn("Main session", text)
        self.assertIn("no feature", text)
        self.assertIn("+5 more", text)

    def test_values_are_escaped(self) -> None:
        data = sample(time.time())
        data["features"][0].update(project="/w/<b>x</b>", feature="<script>alert(1)</script>")
        data["roles"][0]["role"] = "<img src=x>"
        data["main"]["families"] = {"<i>fam</i>": {"weighted": 135.0}}
        text = costs_section(Translator("en"), data)
        for raw in ("<script>", "<img", "<b>x", "<i>fam"):
            self.assertNotIn(raw, text)
        self.assertIn("&lt;script&gt;", text)

    def test_no_data_gives_a_short_note(self) -> None:
        empty = {"window_days": 7, "total_weighted": 0.0, "main": {"weighted": 0.0, "families": {}},
                 "subagent": {"weighted": 0.0, "families": {}}, "features": [], "roles": [],
                 "features_omitted": 0, "roles_omitted": 0}
        text = costs_section(Translator("de"), empty)
        self.assertIn("Keine Kosten", text)
        self.assertNotIn("<table", text)


class DetailTests(TempHomeTestCase):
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

    def html(self) -> str:
        app.detail(config=Config(language="de"), now=self.now)
        return paths.detail_file().read_text()

    def test_report_has_families_per_part(self) -> None:
        data = costs.report(now=self.now, roots=[self.root])
        self.assertEqual(sorted(data["main"]["families"]), ["opus", "sonnet"])
        self.assertEqual(list(data["subagent"]["families"]), ["haiku"])

    def test_detail_has_the_section(self) -> None:
        text = self.html()
        self.assertIn("<h2>Kosten</h2>", text)
        self.assertIn("myapp / feat-a", text)
        self.assertNotIn("/work/myapp", text)

    def test_second_call_uses_the_cache(self) -> None:
        self.html()
        self.assertTrue(paths.costs_cache_file().exists())
        with mock.patch("tokentempo.costs.report", side_effect=AssertionError("read the logs again")):
            self.assertIn("myapp / feat-a", self.html())

    def test_old_cache_is_rebuilt(self) -> None:
        self.html()
        later = self.now + 16 * 60
        with mock.patch("tokentempo.costs.report", wraps=costs.report) as spy:
            app.detail(config=Config(language="de"), now=later)
        self.assertEqual(spy.call_count, 1)

    def test_damaged_cache_is_rebuilt(self) -> None:
        paths.costs_cache_file().write_text("{not json")
        self.assertIn("myapp / feat-a", self.html())
        saved = json.loads(paths.costs_cache_file().read_text())
        self.assertEqual(saved["saved_at"], int(self.now))

    def test_cache_holds_no_message_text(self) -> None:
        self.html()
        self.assertNotIn("geheimer", paths.costs_cache_file().read_text())

    def test_json_export_has_the_costs(self) -> None:
        data = json.loads(app.export_json(Config(), self.now))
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

    def test_json_default_still_has_the_costs(self) -> None:
        self.assertIsNotNone(json.loads(app.export_json(Config(), self.now))["costs"])

    def test_json_export_costs_is_null_when_the_report_fails(self) -> None:
        with mock.patch("tokentempo.costs.report", side_effect=OSError("unreadable")):
            data = json.loads(app.export_json(Config(), self.now))
        self.assertIn("costs", data)
        self.assertIsNone(data["costs"])
