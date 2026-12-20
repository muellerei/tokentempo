"""The JSON contract: English, stable names and values; whole weighted tokens; versions.

Runs every `--json` command and every MCP tool over one fixture, in both languages, and looks at the raw
output. Texts for humans follow `language`, the machine-readable names and values never do.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import time
from pathlib import Path
from unittest import mock

from helpers import DAY, WEEK, TempHomeTestCase, response, synthetic_week
from test_costs import write_lines, write_meta

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app, mcp, paths  # noqa: E402
from tokentempo.config import Config, save_config  # noqa: E402
from tokentempo.jsonio import write_json_atomic  # noqa: E402
from tokentempo.model import Snapshot, Window  # noqa: E402
from tokentempo.store import Store  # noqa: E402

# Tokens whose weight (1 + 1 + 1 + 0.1 * 7 = 3.7) sums with floating point residue.
ODD_USAGE = {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": 1, "cache_read_input_tokens": 7}
WEIGHT_KEYS = ("weighted", "total_weighted", "feature_tokens", "typical_week_tokens")
FORBIDDEN = ("unbekannt", "ohne Feature", "ohne Branch")
LANGUAGES = ("de", "en")
PER_HOUR = 1000.0


def _family(share: float, weighted: float) -> dict:
    return {"share": share, "weighted": weighted}


# A baseline as `costs --baseline` wrote it: weighted tokens with a decimal place.
BASELINE = {"files": 3, "generated_at": 1700000000, "since": 1700000000 - 14 * DAY, "window_days": 14,
            "total_weighted": 77463895.6, "raw": {},
            "roles": {"main": {"share": 0.7, "weighted": 54224727.9, "families": {"opus": _family(0.7, 54224727.9)}},
                      "subagent": {"share": 0.3, "weighted": 23239167.7,
                                   "families": {"sonnet": _family(0.3, 23239167.7)}}}}


def odd(ts: float, msg_id: str, **kwargs: object) -> dict:
    record = response(ts, msg_id, "claude-opus-5-5", **kwargs)
    record["message"]["usage"] = ODD_USAGE
    return record


def cli_json(*argv: str) -> object:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cli.main(list(argv)) in (0, None)
    return json.loads(out.getvalue())


def tool(name: str, arguments: "dict | None" = None) -> object:
    result = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": name, "arguments": arguments or {}}})["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def without_clock(value: object) -> str:
    """The output without the second it was made in (two runs cannot share it)."""
    return re.sub(r'"(generated_at|since)": \d+', "", json.dumps(value, sort_keys=True))


def without_language(value: object) -> object:
    """`json` names the language it was made in; that is the one value meant to follow the setting."""
    if isinstance(value, dict) and "language" in value:
        return {k: v for k, v in value.items() if k not in ("language", "language_setting")}
    return value


def walk(value: object, path: str = ""):
    """(path, key, value) of every entry of nested dicts and lists."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield path, key, item
            yield from walk(item, f"{path}.{key}")
    elif isinstance(value, list):
        for item in value:
            yield from walk(item, path + "[]")


class ContractFixture(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = int(time.time())
        reset = self.now + WEEK // 2
        app.save_snapshot(Snapshot(self.now, "statusline", {
            "seven_day": Window("seven_day", 40, reset),
            "five_hour": Window("five_hour", 22, self.now + 7800)}, plan="Max"), None)
        first = self.now // 3600 - 4 * 168
        write_json_atomic(paths.session_history_file(), {
            "generated_at": self.now, "files": 1, "start_hour": first,
            "values": [PER_HOUR / 10] * (self.now // 3600 - first + 1)})  # 0.1 per cell, summed over weeks
        self.root = Path(self._tmp.name) / "logs"
        n = self.now
        records = []
        for name in ("f1", "f2", "f3", "f4", "f5"):
            records += [odd(n - DAY, f"{name}-{i}", branch=name) for i in range(30)]
        # the two special cases of one project must stay two items
        records += [odd(n - DAY, "m-main", branch="main"), odd(n - DAY, "m-main2", branch="main"),
                    odd(n - DAY, "m-none", branch=None)]
        write_lines(self.root / "proj" / "s1.jsonl", records)
        agents = self.root / "proj" / "s1" / "subagents"
        write_lines(agents / "agent-a1.jsonl", [odd(n - DAY, "a1", branch="f1", sidechain=True)])
        write_meta(agents / "agent-a1.meta.json", "builder", "sonnet", "toolu_A")
        write_lines(agents / "agent-c1.jsonl", [odd(n - DAY, "c1", branch="f1", sidechain=True)])  # no meta
        write_json_atomic(paths.baseline_file(), BASELINE)
        with paths.guard_log_file().open("w", encoding="utf-8") as handle:
            for line in ({"ts": n - 3600, "decision": "none", "family": "sonnet", "level": "onpace", "factor": 1.2,
                          "toolUseId": "toolu_A", "subagent_type": "builder"},
                         {"ts": n - 3600, "decision": "none", "family": "unknown", "level": "unknown"},
                         {"ts": n - 3600}):  # an old line without any of the fields
                handle.write(json.dumps(line) + "\n")
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root])
        patcher.start()
        self.addCleanup(patcher.stop)

    def outputs(self, language: str) -> "dict[str, object]":
        save_config(Config(language=language))
        with mock.patch("tokentempo.app.detect_language", return_value=language):
            return {
                "budget": cli_json("budget", "--json"),
                "reserve": cli_json("budget", "--reserve", "5", "--json"),
                "reserve-like": cli_json("budget", "--reserve-like", "f1", "--json"),
                "reserve-no-basis": cli_json("budget", "--reserve-like", "nowhere", "--json"),
                "costs": cli_json("costs", "--json", "--limit", "0"),
                "guard-stats": cli_json("guard-stats", "--json"),
                "json": json.loads(app.export_json(Config(language=language), self.now)),
                "mcp budget_status": tool("budget_status"),
                "mcp rhythm": tool("rhythm"),
                "mcp costs": tool("costs", {"limit": 0}),
                "mcp reserve": tool("reserve", {"branch": "f1"}),
                "mcp guard_stats": tool("guard_stats"),
                "baseline-compare": cli_json("costs", "--compare-baseline", "--json"),
                "mcp baseline_compare": tool("baseline_compare"),
            }


class NamesTests(ContractFixture):
    def test_no_german_name_or_value_in_any_output(self) -> None:
        for language in LANGUAGES:
            for name, data in self.outputs(language).items():
                text = json.dumps(data, ensure_ascii=False)
                with self.subTest(language=language, output=name):
                    self.assertIsNone(re.search(r'"lagen?"', text))
                    for word in FORBIDDEN:
                        self.assertNotIn(word, text)

    def test_outputs_do_not_depend_on_the_language(self) -> None:
        german, english = (self.outputs(language) for language in LANGUAGES)
        for name in german:
            with self.subTest(output=name):
                self.assertEqual(without_clock(without_language(german[name])),
                                 without_clock(without_language(english[name])))

    def test_budget_has_a_level_per_window(self) -> None:
        data = self.outputs("de")["budget"]
        self.assertIn("level", data["windows"]["week"])
        self.assertIn("level", data["windows"]["five"])

    def test_reserve_notes_are_fixed_english_texts(self) -> None:
        outputs = self.outputs("de")
        self.assertEqual(outputs["reserve-like"]["note"], "rough estimate")
        self.assertEqual(outputs["reserve-no-basis"]["note"], "branch not found in the window")
        self.assertIn("level", outputs["reserve"])

    def test_guard_stats_counts_missing_and_unknown_apart(self) -> None:
        data = self.outputs("de")["guard-stats"]
        self.assertEqual(data["families"], {"missing": 1, "sonnet": 1, "unknown": 1})
        self.assertEqual(data["levels"], {"missing": 1, "onpace": 1, "unknown": 1})
        self.assertEqual(data["decisions"]["missing"], 1)

    def test_costs_keeps_no_feature_and_no_branch_as_two_items(self) -> None:
        items = self.outputs("de")["costs"]["features"]
        special = [(f["kind"], f["feature"]) for f in items if f["kind"] != "feature"]
        self.assertEqual(sorted(special), [("no_branch", None), ("no_feature", None)])
        self.assertTrue(all(f["feature"] for f in items if f["kind"] == "feature"))

    def test_role_without_agent_type_is_unknown_and_levels_are_named_levels(self) -> None:
        roles = self.outputs("de")["costs"]["roles"]
        self.assertEqual(sorted(r["role"] for r in roles), ["builder", "unknown"])
        self.assertEqual([r["levels"] for r in roles if r["role"] == "builder"], [{"onpace": 1}])


class LanguageFieldTests(ContractFixture):
    def export(self, setting: str, detected: str) -> dict:
        with mock.patch("tokentempo.app.detect_language", return_value=detected):
            return json.loads(app.export_json(Config(language=setting), self.now))

    def test_json_delivers_the_resolved_language_and_the_setting(self) -> None:
        for language in LANGUAGES:
            with self.subTest(language=language):
                data = self.export(language, language)
                self.assertEqual(data["language"], language)
                self.assertEqual(data["language_setting"], language)

    def test_auto_is_resolved_by_the_core_and_the_setting_stays_auto(self) -> None:
        for detected in LANGUAGES:
            with self.subTest(detected=detected):
                data = self.export("auto", detected)
                self.assertEqual((data["language"], data["language_setting"]), (detected, "auto"))

    def test_an_unknown_value_from_an_old_file_counts_as_auto(self) -> None:
        data = self.export("fr", "en")
        self.assertEqual((data["language"], data["language_setting"]), ("en", "auto"))

    def test_the_resolved_language_is_always_de_or_en(self) -> None:
        for setting in ("auto", "de", "en", "fr"):
            self.assertIn(self.export(setting, "en")["language"], LANGUAGES)


class NumbersTests(ContractFixture):
    def weights(self, data: object) -> "list[tuple[str, object]]":
        return [(f"{path}.{key}", value) for path, key, value in walk(data) if key in WEIGHT_KEYS]

    def test_weighted_tokens_are_whole_numbers_everywhere(self) -> None:
        for name, data in self.outputs("en").items():
            found = self.weights(data)
            with self.subTest(output=name):
                for where, value in found:
                    if value is not None:
                        self.assertIs(type(value), int, f"{where} = {value!r}")
        self.assertTrue(self.weights(self.outputs("en")["costs"]))
        self.assertTrue(self.weights(self.outputs("en")["reserve-like"]))

    def test_matrix_from_logs_has_whole_numbers(self) -> None:
        for name in ("mcp rhythm",):
            rhythm = self.outputs("en")[name]
            self.assertEqual(rhythm["source"], "logs")
            cells = [v for row in rhythm["matrix"] for v in row]
            self.assertTrue(any(cells))
            self.assertTrue(all(type(v) is int for v in cells), cells)
        self.assertEqual(self.outputs("en")["json"]["rhythm"]["source"], "logs")
        self.assertEqual(self.outputs("en")["json"]["rhythm"]["own_days"], 0)

    def test_matrix_from_own_measurements_has_two_decimals(self) -> None:
        store = Store(paths.database_file())
        for k in range(1, 4):
            for ts, used, r in synthetic_week(self.now + 3 * DAY - k * WEEK, 70 + k):
                store.record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, r)}))
        rhythm = json.loads(app.export_json(Config(language="en"), self.now))["rhythm"]
        self.assertNotIn("source", rhythm)
        cells = [v for row in rhythm["matrix"] for v in row]
        self.assertTrue(any(v != round(v, 1) for v in cells), "fixture must produce long fractions")
        self.assertTrue(all(round(v, 2) == v for v in cells), cells)

    def test_baseline_comparison_carries_no_weighted_tokens_with_decimals(self) -> None:
        outputs = self.outputs("en")
        for name in ("baseline-compare", "mcp baseline_compare"):
            with self.subTest(output=name):
                self.assertEqual(outputs[name]["status"], "ok")
                self.assertEqual(self.weights(outputs[name]), [])
                self.assertNotIn("77463895", json.dumps(outputs[name]))
        self.assertEqual(json.loads(paths.baseline_file().read_text()), BASELINE)  # the file stays as written

    def test_estimate_sums_unrounded_posts_and_rounds_once(self) -> None:
        # 3.7 + 3.7 = 7.4: rounding each post first would give 4 + 4 = 8
        for name in ("a", "b"):
            write_lines(self.root / name / "s.jsonl", [odd(self.now - DAY, f"g-{name}", branch="g1", cwd=f"/work/{name}")])
        data = app.reserve(like="g1", cwd="/work", now=self.now)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["feature_tokens"], 7)

    def test_sums_are_rounded_only_at_the_output(self) -> None:
        data = self.outputs("en")["costs"]
        exact = 3.7 * (5 * 30 + 3)  # the main-session responses of the fixture
        self.assertEqual(data["main"]["weighted"], round(exact))
        self.assertLessEqual(abs(sum(f["weighted"] for f in data["features"]) - data["total_weighted"]), len(data["features"]))


class VersionTests(ContractFixture):
    def test_versions(self) -> None:
        outputs = self.outputs("en")
        for name in ("budget", "reserve", "guard-stats", "json", "mcp budget_status", "mcp reserve",
                     "mcp guard_stats"):
            with self.subTest(output=name):
                self.assertEqual(outputs[name]["version"], 2)
        code, text = app.doctor(as_json=True)
        self.assertEqual(json.loads(text)["version"], 1)

    def test_budget_file_of_the_old_version_counts_as_unknown(self) -> None:
        self.outputs("en")
        data = json.loads(paths.budget_file().read_text())
        data["version"] = 1
        write_json_atomic(paths.budget_file(), data)
        from tokentempo import budget
        self.assertEqual(budget.read_budget(self.now, Config())["status"], "unknown")
