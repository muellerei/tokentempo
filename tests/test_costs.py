"""Costs per feature (branch) and per role: sums, privacy, MCP and command output."""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import time
from pathlib import Path
from unittest import mock

from helpers import DAY, SECRET, TempHomeTestCase, iso, response, synthetic_week

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo.config import Config  # noqa: E402
from tokentempo import app, costs, mcp, paths  # noqa: E402
from tokentempo.i18n import Translator  # noqa: E402


def write_lines(path: Path, records: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n")


def write_meta(path: Path, agent_type: str, model: str, tool_use_id: str) -> None:
    path.write_text(json.dumps({"agentType": agent_type, "model": model, "description": SECRET,
                                "toolUseId": tool_use_id}))


class Fixture(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = time.time()
        self.root = Path(self._tmp.name) / "logs"
        session = self.root / "proj"
        n = self.now
        write_lines(session / "s1.jsonl", [
            response(n - DAY, "m1", "claude-opus-5-5"),
            response(n - DAY, "m1", "claude-opus-5-5"),               # duplicate, counts once
            response(n - DAY, "m2", "claude-sonnet-5-5"),
            response(n - 2 * DAY, "m3", "claude-opus-5-5", branch="main"),
            response(n - 2 * DAY, "m4", "claude-opus-5-5", branch="HEAD"),
            response(n - 2 * DAY, "m5", "claude-haiku-4-5", branch=None),
            response(n - 2 * DAY, "m6", "<synthetic>"),               # never counts
            response(n - 30 * DAY, "m7", "claude-opus-5-5"),          # outside the window
            {"type": "user", "timestamp": iso(n - DAY), "message": {"content": SECRET}},
        ])
        agents = session / "s1" / "subagents"
        write_lines(agents / "agent-a1.jsonl", [response(n - DAY, "a1", "claude-sonnet-5-5", sidechain=True),
                                                response(n - DAY, "a2", "claude-sonnet-5-5", sidechain=True)])
        write_meta(agents / "agent-a1.meta.json", "builder", "sonnet", "toolu_A")
        write_lines(agents / "agent-b1.jsonl", [response(n - DAY, "b1", "claude-opus-5-5", sidechain=True)])
        write_meta(agents / "agent-b1.meta.json", "reviewer", "claude-opus-5-5", "toolu_B")
        write_lines(agents / "agent-c1.jsonl", [response(n - DAY, "c1", "claude-haiku-4-5", sidechain=True)])  # no meta
        guard = [{"ts": n - DAY, "session_id": "s1", "toolUseId": "toolu_A", "subagent_type": "builder",
                  "model": "sonnet", "family": "sonnet", "level": "ease", "factor": 1.4},
                 {"ts": n - DAY, "session_id": "s1", "toolUseId": "toolu_B", "subagent_type": "reviewer",
                  "model": "opus", "family": "opus", "level": "tight", "factor": 0.8}]
        paths.guard_log_file().write_text("\n".join(json.dumps(g) for g in guard) + "\n")
        self.report = costs.report(now=n, roots=[self.root])

    def feature(self, label: str) -> dict:
        found = [f for f in self.report["features"] if f["feature"] == label]
        self.assertEqual(len(found), 1, label)
        return found[0]

    def kind(self, kind: str) -> dict:
        """The item of a kind without a branch name (shared branches, no branch): `feature` is null."""
        found = [f for f in self.report["features"] if f["kind"] == kind]
        self.assertEqual(len(found), 1, kind)
        self.assertIsNone(found[0]["feature"])
        return found[0]

    def role(self, role: str, family: str) -> dict:
        found = [r for r in self.report["roles"] if r["role"] == role and r["family"] == family]
        self.assertEqual(len(found), 1, (role, family))
        return found[0]


class FeatureTests(Fixture):
    def test_sums_per_branch_and_family(self) -> None:
        feat = self.feature("feat-a")
        # main: m1 (once) opus + m2 sonnet; subagents: a1, a2 sonnet, b1 opus, c1 haiku
        self.assertAlmostEqual(feat["main"]["families"]["opus"]["weighted"], 45.0)
        self.assertAlmostEqual(feat["main"]["families"]["sonnet"]["weighted"], 45.0)
        self.assertAlmostEqual(feat["subagent"]["families"]["sonnet"]["weighted"], 90.0)
        self.assertAlmostEqual(feat["subagent"]["families"]["opus"]["weighted"], 45.0)
        self.assertAlmostEqual(feat["subagent"]["families"]["haiku"]["weighted"], 45.0)
        self.assertAlmostEqual(feat["weighted"], 270.0)
        self.assertEqual(feat["project"], "/work/app")
        self.assertEqual(feat["raw"]["cache_read_input_tokens"], 6 * 100)

    def test_main_and_head_are_without_feature(self) -> None:
        feat = self.kind("no_feature")
        self.assertAlmostEqual(feat["weighted"], 90.0)  # m3 (main) + m4 (HEAD)
        self.assertEqual(feat["kind"], "no_feature")
        self.assertEqual(self.feature("feat-a")["kind"], "feature")

    def test_missing_branch_is_without_branch(self) -> None:
        feat = self.kind("no_branch")
        self.assertAlmostEqual(feat["weighted"], 45.0)
        self.assertEqual(feat["kind"], "no_branch")
        self.assertIn("haiku", feat["main"]["families"])

    def test_duplicates_synthetic_and_window(self) -> None:
        # m1 once, m2, m3, m4, m5, a1, a2, b1, c1 = 9 responses of 45
        self.assertAlmostEqual(self.report["total_weighted"], 9 * 45.0)
        self.assertNotIn("synthetic", json.dumps(self.report))

    def test_window_days_option(self) -> None:
        short = costs.report(now=self.now, roots=[self.root], days=1.5)
        self.assertAlmostEqual(short["total_weighted"], 6 * 45.0)  # the two-day-old ones drop out
        self.assertEqual(short["window_days"], 1.5)

    def test_no_message_content_in_output(self) -> None:
        self.assertNotIn(SECRET, json.dumps(self.report))
        self.assertNotIn(SECRET, costs.format_table(self.report, Translator("de")))
        self.assertNotIn("Auftragstext", json.dumps(self.report))


class RoleTests(Fixture):
    def test_sums_per_role_and_family_from_meta_and_guard_log(self) -> None:
        builder = self.role("builder", "sonnet")
        self.assertAlmostEqual(builder["weighted"], 90.0)
        self.assertEqual(builder["agents"], 1)
        self.assertEqual(builder["levels"], {"ease": 1})
        reviewer = self.role("reviewer", "opus")
        self.assertAlmostEqual(reviewer["weighted"], 45.0)
        self.assertEqual(reviewer["levels"], {"tight": 1})
        self.assertEqual(reviewer["raw"]["input_tokens"], 10)

    def test_requested_families_and_factor_median_from_guard_log(self) -> None:
        agents = self.root / "proj" / "s1" / "subagents"
        write_lines(agents / "agent-a2.jsonl", [response(self.now - DAY, "a3", "claude-sonnet-5-5", sidechain=True)])
        write_meta(agents / "agent-a2.meta.json", "builder", "sonnet", "toolu_A2")
        write_lines(agents / "agent-a3.jsonl", [response(self.now - DAY, "a4", "claude-sonnet-5-5", sidechain=True)])
        write_meta(agents / "agent-a3.meta.json", "builder", "sonnet", "toolu_A3")
        extra = [{"ts": self.now, "toolUseId": "toolu_A2", "family": "opus", "level": "ease", "factor": 2.0},
                 {"ts": self.now, "toolUseId": "toolu_A3", "family": "sonnet", "level": "ease", "factor": None}]
        with paths.guard_log_file().open("a") as handle:
            handle.write("".join(json.dumps(e) + "\n" for e in extra))
        report = costs.report(now=self.now, roots=[self.root])
        builder = [r for r in report["roles"] if r["role"] == "builder" and r["family"] == "sonnet"][0]
        self.assertEqual(builder["requested"], {"opus": 1, "sonnet": 2})
        self.assertAlmostEqual(builder["factor_median"], 1.7)
        reviewer = [r for r in report["roles"] if r["role"] == "reviewer"][0]
        self.assertEqual(reviewer["requested"], {"opus": 1})
        self.assertAlmostEqual(reviewer["factor_median"], 0.8)

    def test_requested_and_factor_empty_without_log_entry(self) -> None:
        unknown = self.role("unknown", "haiku")
        self.assertEqual(unknown["requested"], {})
        self.assertIsNone(unknown["factor_median"])

    def test_subagent_without_meta_is_unknown_role(self) -> None:
        self.assertAlmostEqual(self.role("unknown", "haiku")["weighted"], 45.0)

    def test_main_session_is_not_a_role(self) -> None:
        self.assertEqual({r["role"] for r in self.report["roles"]}, {"builder", "reviewer", "unknown"})

    def test_role_from_guard_log_when_meta_has_no_type(self) -> None:
        agents = self.root / "proj" / "s1" / "subagents"
        (agents / "agent-a1.meta.json").write_text(json.dumps({"toolUseId": "toolu_A"}))
        report = costs.report(now=self.now, roots=[self.root])
        self.assertIn(("builder", "sonnet"), {(r["role"], r["family"]) for r in report["roles"]})

    def test_meta_type_wins_over_guard_log(self) -> None:
        line = {"ts": self.now, "toolUseId": "toolu_A", "subagent_type": "anderer", "family": "opus", "level": "tight"}
        paths.guard_log_file().write_text(json.dumps(line) + "\n")
        report = costs.report(now=self.now, roots=[self.root])
        roles = {r["role"] for r in report["roles"]}
        self.assertIn("builder", roles)
        self.assertNotIn("anderer", roles)

    def test_broken_meta_and_log_do_not_fail(self) -> None:
        agents = self.root / "proj" / "s1" / "subagents"
        (agents / "agent-a1.meta.json").write_text("{kaputt")
        paths.guard_log_file().write_text("nicht json\n")
        report = costs.report(now=self.now, roots=[self.root])
        self.assertAlmostEqual(report["total_weighted"], 9 * 45.0)


class OutputTests(Fixture):
    def run_cli(self, *args: str) -> str:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(cli.main(["costs", *args]), 0)
        return buffer.getvalue()

    def setUp(self) -> None:
        super().setUp()
        from unittest import mock
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root])
        patcher.start()
        self.addCleanup(patcher.stop)
        language = mock.patch("tokentempo.app.detect_language", return_value="de")  # no real `defaults` call
        language.start()
        self.addCleanup(language.stop)

    def test_table_has_features_and_roles(self) -> None:
        text = self.run_cli()
        for expected in ("feat-a", "ohne Feature", "ohne Branch", "builder", "reviewer", "opus", "sonnet"):
            self.assertIn(expected, text)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("\u2014", text)

    def test_table_cells_carry_no_control_or_bidi_characters(self) -> None:
        bad = "x\x1b]0;X\x07y\nz\u202eq\x9b"
        data = json.loads(json.dumps(self.report))
        for feature in data["features"]:
            feature["project"] = "/work/" + bad
            if feature["feature"] == "feat-a":
                feature["feature"] = "br" + bad
        for role in data["roles"]:
            role["role"] = "ro" + bad
        plain = costs.format_table(json.loads(json.dumps(self.report)), Translator("de"))
        text = costs.format_table(data, Translator("de"))
        self.assertEqual(len(text.splitlines()), len(plain.splitlines()))
        self.assertIsNone(re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]", text))
        self.assertIn("br" + "x?]0;X?y?z?q?", text)

    def test_json_option_and_days(self) -> None:
        data = json.loads(self.run_cli("--json"))
        self.assertEqual(data["window_days"], 14)
        self.assertEqual(json.loads(self.run_cli("--json", "--days", "1.5"))["window_days"], 1.5)
        self.assertNotIn(SECRET, json.dumps(data))

    def test_whole_days_are_an_int_in_json(self) -> None:
        self.assertIn('"window_days": 7,', self.run_cli("--json", "--days", "7"))
        self.assertIn('"window_days": 1.5,', self.run_cli("--json", "--days", "1.5"))

    def test_invalid_days_rejected(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["costs", "--days", "0"])

    def test_force_without_baseline_rejected(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["costs", "--force"])
        self.assertEqual(caught.exception.code, 2)

    def test_table_shows_requested_and_factor(self) -> None:
        text = self.run_cli()
        self.assertIn("angefordert", text)
        self.assertIn("1,4", text)

    def test_english_table(self) -> None:
        from unittest import mock
        with mock.patch("tokentempo.app.detect_language", return_value="en"):
            text = self.run_cli()
            short = self.run_cli("--days", "1.5")
        self.assertIn("Costs of the last 14 days (weighted tokens, cache reads at 0.1), total", text)
        self.assertIn("Costs of the last 1.5 days", short)
        for expected in ("Project", "Main session", "Subagents", "requested", "Factor", "no feature", "no branch"):
            self.assertIn(expected, text)
        self.assertIn("1.4", text)  # decimal point
        self.assertNotIn("ohne Feature", text)
        self.assertNotIn("angefordert", text)

    def test_german_table_uses_decimal_comma_and_dots_for_thousands(self) -> None:
        text = self.run_cli("--days", "1.5")
        self.assertIn("Kosten der letzten 1,5 Tage (gewichtete Tokens, Cache-Lesen mit 0,1), gesamt", text)
        data = costs.report(now=self.now, roots=[self.root])
        big = dict(data, total_weighted=1234567.0)
        self.assertIn("gesamt 1.234.567", costs.format_table(big, Translator("de")))
        self.assertIn("total 1,234,567", costs.format_table(big, Translator("en")))

    def test_table_without_data(self) -> None:
        empty = costs.report(now=self.now, roots=[])
        self.assertIn("(keine Daten)", costs.format_table(empty, Translator("de")))
        self.assertIn("(no data)", costs.format_table(empty, Translator("en")))

    def test_help_texts(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), self.assertRaises(SystemExit):
            cli.main(["costs", "--help"])
        for option in ("--json", "--days", "--baseline", "--force"):
            self.assertIn(option, buffer.getvalue())

    def test_mcp_costs_equals_command_json(self) -> None:
        response = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "costs"}})
        result = response["result"]
        self.assertFalse(result["isError"])
        mcp_data = json.loads(result["content"][0]["text"])
        cli_data = json.loads(self.run_cli("--json"))
        for data in (mcp_data, cli_data):
            data.pop("generated_at"), data.pop("since")
        self.assertEqual(mcp_data, cli_data)


class CompactTests(Fixture):
    """Compact default output: summaries from all items, top lists with a limit, filters."""

    def setUp(self) -> None:
        super().setUp()
        from unittest import mock
        for target, kwargs in (("tokentempo.sessionlogs.log_roots", {"return_value": [self.root]}),
                               ("tokentempo.app.detect_language", {"return_value": "de"})):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *args: str) -> str:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(cli.main(["costs", *args]), 0)
        return buffer.getvalue()

    def many(self, count: int, cwd: str = "/work/many") -> None:
        records = []
        for i in range(count):
            records.append(response(self.now - DAY, f"many-{i}", "claude-opus-5-5", branch=f"b{i:03d}", cwd=cwd))
            records.append(response(self.now - DAY, f"many-s{i}", "claude-sonnet-5-5", branch=f"b{i:03d}", cwd=cwd,
                                    sidechain=True))
        write_lines(self.root / "many" / "m1.jsonl", records)

    def test_report_has_summaries_over_all_items(self) -> None:
        data = costs.report(now=self.now, roots=[self.root])
        self.assertEqual(data["families"]["opus"]["weighted"] + data["families"]["sonnet"]["weighted"]
                         + data["families"]["haiku"]["weighted"], data["total_weighted"])
        self.assertEqual(round(data["main"]["weighted"] + data["subagent"]["weighted"], 1), data["total_weighted"])
        self.assertEqual(data["subagent"]["weighted"], 4 * 45)

    def test_default_limit_is_10_and_counts_are_given(self) -> None:
        self.many(25)
        data = json.loads(self.run_cli("--json"))
        self.assertEqual(len(data["features"]), 10)
        self.assertEqual(data["features_total"], 25 + len(self.report["features"]))
        self.assertEqual(data["features_omitted"], data["features_total"] - 10)
        self.assertEqual(data["limit"], 10)
        full = costs.report(now=self.now, roots=[self.root])
        self.assertEqual(data["roles_total"], len(full["roles"]))
        self.assertEqual(data["roles_omitted"], 0)
        self.assertEqual(data["total_weighted"], full["total_weighted"])  # the sums come from all items
        self.assertEqual(data["families"], full["families"])
        weights = [f["weighted"] for f in data["features"]]
        self.assertEqual(weights, sorted(weights, reverse=True))

    def test_limit_zero_is_everything(self) -> None:
        self.many(25)
        data = json.loads(self.run_cli("--json", "--limit", "0"))
        self.assertEqual(len(data["features"]), data["features_total"])
        self.assertEqual(data["features_omitted"], 0)
        self.assertEqual(json.loads(self.run_cli("--json", "--limit", "3"))["features"],
                         data["features"][:3])

    def test_roles_are_limited_too(self) -> None:
        data = json.loads(self.run_cli("--json", "--limit", "1"))
        self.assertEqual(len(data["roles"]), 1)
        self.assertEqual(data["roles_omitted"], data["roles_total"] - 1)
        self.assertGreater(data["roles_omitted"], 0)

    def test_branch_filter(self) -> None:
        data = json.loads(self.run_cli("--json", "--branch", "feat-a"))
        self.assertEqual([f["feature"] for f in data["features"]], ["feat-a"])
        self.assertEqual(data["features_total"], 1)
        self.assertEqual(data["total_weighted"], self.feature("feat-a")["weighted"])
        self.assertEqual(data["filter"], {"project": None, "branch": "feat-a"})
        self.assertEqual({r["role"] for r in data["roles"]}, {"builder", "reviewer", "unknown"})

    def test_project_filter_includes_subdirectories(self) -> None:
        self.many(2, cwd="/work/many/sub")
        for given in ("/work/many", "/work/many/sub"):
            data = json.loads(self.run_cli("--json", "--project", given))
            self.assertEqual({f["project"] for f in data["features"]}, {"/work/many/sub"}, given)
        data = json.loads(self.run_cli("--json", "--project", "/work/app"))
        self.assertEqual({f["project"] for f in data["features"]}, {"/work/app"})
        self.assertEqual(json.loads(self.run_cli("--json", "--project", "/nowhere"))["features"], [])
        self.assertEqual(json.loads(self.run_cli("--json", "--project", "/work/ap"))["features"], [])

    def test_filters_narrow_the_summaries_and_roles(self) -> None:
        self.many(2, cwd="/work/many")
        data = json.loads(self.run_cli("--json", "--project", "/work/many"))
        self.assertEqual(data["total_weighted"], 4 * 45)
        self.assertEqual(data["subagent"]["weighted"], 2 * 45)
        self.assertEqual([(r["role"], r["family"]) for r in data["roles"]], [("unknown", "sonnet")])

    def test_table_shows_the_cut_and_the_summary(self) -> None:
        self.many(25)
        text = self.run_cli("--limit", "5")
        omitted = json.loads(self.run_cli("--json", "--limit", "5"))["features_omitted"]
        self.assertIn(f"+{omitted} weitere", text)
        self.assertNotIn("weitere", self.run_cli("--limit", "0"))
        from unittest import mock
        with mock.patch("tokentempo.app.detect_language", return_value="en"):
            self.assertIn(f"+{omitted} more", self.run_cli("--limit", "5"))

    def test_table_without_cut_has_no_more_line(self) -> None:
        self.assertNotIn("weitere", self.run_cli())

    def test_invalid_options_are_parser_errors(self) -> None:
        for args in (["--limit", "-1"], ["--limit", "x"], ["--limit", "1.5"], ["--limit", "100001"],
                     ["--project", ""], ["--branch", ""], ["--baseline", "--limit", "5"],
                     ["--baseline", "--branch", "x"], ["--baseline", "--project", "/p"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["costs", *args])
            self.assertEqual(caught.exception.code, 2)

    def test_table_names_an_active_filter(self) -> None:
        self.many(2, cwd="/work/many")
        self.assertNotIn("Filter", self.run_cli())
        text = self.run_cli("--project", "/work/many", "--branch", "b000")
        self.assertIn("Filter: Projekt /work/many, Branch b000", text)
        self.assertIn("Filter: Projekt /work/many", self.run_cli("--project", "/work/many"))
        self.assertNotIn("Branch b000", self.run_cli("--project", "/work/many"))
        from unittest import mock
        with mock.patch("tokentempo.app.detect_language", return_value="en"):
            self.assertIn("Filter: project /work/many, branch b000",
                          self.run_cli("--project", "/work/many", "--branch", "b000"))

    def test_filter_line_is_sanitized(self) -> None:
        self.many(1)
        data = costs.limited(costs.report(now=self.now, roots=[self.root]), 10, "/p\x1b[31m\u202e", None)
        text = costs.format_table(data, Translator("de"))
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\u202e", text)

    def test_whole_valued_float_limit_is_accepted(self) -> None:
        costs.check_options(5.0)
        limit = json.loads(app.costs_json(limit=5.0))["limit"]
        self.assertEqual(limit, 5)
        self.assertIsInstance(limit, int)
        for bad in (5.5, True, float("nan"), float("inf"), -1.0, 100001.0):
            with self.subTest(limit=bad), self.assertRaises(ValueError):
                costs.check_options(bad)

    def test_relative_project_is_resolved_against_the_working_directory(self) -> None:
        import os
        here = os.getcwd()
        write_lines(self.root / "here" / "h1.jsonl",
                    [response(self.now - DAY, "here-1", "claude-opus-5-5", branch="b-here", cwd=here)])
        self.assertEqual(costs.resolve_project("."), here)
        data = costs.report(now=self.now, roots=[self.root], project=".")
        self.assertEqual([f["feature"] for f in data["features"]], ["b-here"])

    def test_central_validation(self) -> None:
        for kwargs in ({"limit": -1}, {"limit": True}, {"limit": 1.5}, {"limit": "5"}, {"limit": 100001},
                       {"project": ""}, {"project": 3}, {"branch": ""}, {"branch": 3}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                app.costs_json(**kwargs)

    def test_mcp_costs_equals_command_json_with_options(self) -> None:
        self.many(25)
        write_lines(self.root / "window" / "w1.jsonl", [
            response(self.now - 3600, "recent", "claude-opus-5-5", branch="recent"),   # inside 6 hours
            response(self.now - 10 * DAY, "older", "claude-opus-5-5", branch="older"),  # between 7 and 14 days
        ])
        for arguments, args in (({"days": 0.25}, ["--days", "0.25"]),
                                ({"days": 7, "limit": 3}, ["--days", "7", "--limit", "3"]),
                                ({}, []),
                                ({"limit": 3}, ["--limit", "3"]),
                                ({"limit": 0}, ["--limit", "0"]),
                                ({"branch": "feat-a"}, ["--branch", "feat-a"]),
                                ({"project": "/work/many", "limit": 4}, ["--project", "/work/many", "--limit", "4"])):
            with self.subTest(arguments=arguments):
                result = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                     "params": {"name": "costs", "arguments": arguments}})["result"]
                self.assertFalse(result["isError"])
                mcp_data, cli_data = json.loads(result["content"][0]["text"]), json.loads(self.run_cli("--json", *args))
                for data in (mcp_data, cli_data):
                    data.pop("generated_at"), data.pop("since")
                self.assertEqual(mcp_data, cli_data)
                self.assertEqual(mcp_data["window_days"], arguments.get("days", 14))
                if arguments.get("days") == 0.25:
                    self.assertEqual([f["feature"] for f in mcp_data["features"]], ["recent"])

    def test_mcp_costs_rejects_invalid_arguments_and_has_a_closed_schema(self) -> None:
        for arguments in ({"limit": -1}, {"limit": "x"}, {"limit": 1.5}, {"limit": True}, {"project": ""},
                          {"branch": ""}, {"branch": 5}, {"days": 0}, {"days": -1}, {"days": 3651},
                          {"days": "x"}, {"days": True}):
            with self.subTest(arguments=arguments):
                result = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                     "params": {"name": "costs", "arguments": arguments}})["result"]
                self.assertTrue(result["isError"])
        schema = mcp.TOOLS["costs"]["schema"]
        self.assertEqual(set(schema["properties"]), {"limit", "project", "branch", "days"})
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(schema["properties"]["limit"]["type"], "integer")
        self.assertEqual(schema["properties"]["limit"]["minimum"], 0)
        self.assertEqual(schema["properties"]["limit"]["maximum"], costs.MAX_LIMIT)
        self.assertEqual(schema["properties"]["limit"]["default"], costs.DEFAULT_LIMIT)
        self.assertEqual(schema["properties"]["days"]["type"], "number")
        self.assertEqual(schema["properties"]["days"]["exclusiveMinimum"], 0)
        self.assertEqual(schema["properties"]["days"]["maximum"], costs.MAX_DAYS)
        self.assertEqual(schema["properties"]["days"]["default"], costs.REPORT_DAYS)

    def test_default_output_is_small(self) -> None:
        self.many(300)
        self.assertLess(len(self.run_cli("--json")), 40000)


class PeriodTests(Fixture):
    """A period from start to end counts half open (`since <= ts < until`); `days` stays as it was."""

    def setUp(self) -> None:
        super().setUp()
        self.start = int(self.now) - 10 * DAY
        write_lines(self.root / "proj" / "edge.jsonl", [
            response(self.start - 1, "e0", "claude-opus-5-5", branch="edge"),   # one second before
            response(self.start, "e1", "claude-opus-5-5", branch="edge"),       # exactly on the start
            response(self.start + DAY, "e2", "claude-opus-5-5", branch="edge"),
            response(self.start + 2 * DAY, "e3", "claude-opus-5-5", branch="edge")])  # exactly on the end

    def edge(self, period: tuple) -> int:
        """Entries of the branch `edge` in the period (every entry weighs the same)."""
        one = costs.report(now=self.now, roots=[self.root], rounded=False,
                           period=(self.start + DAY, self.start + DAY + 1))["total_weighted"]
        data = costs.report(now=self.now, roots=[self.root], rounded=False, period=period)
        found = [f for f in data["features"] if f["feature"] == "edge"]
        return round(found[0]["weighted"] / one) if found else 0

    def test_the_start_counts_and_the_end_does_not(self) -> None:
        self.assertEqual(self.edge((self.start, self.start + 2 * DAY)), 2)

    def test_the_entry_one_second_before_the_start_does_not_count(self) -> None:
        self.assertEqual(self.edge((self.start - 1, self.start + 2 * DAY)), 3)
        self.assertEqual(self.edge((self.start, self.start + 2 * DAY)), 2)

    def test_period_fields(self) -> None:
        data = costs.report(now=self.now, roots=[self.root], period=(self.start, self.start + 3.5 * DAY))
        self.assertEqual((data["since"], data["window_days"]), (self.start, 3.5))

    def test_window_days_has_three_places(self) -> None:
        data = costs.report(now=self.now, roots=[self.root], period=(0, 100000))
        self.assertEqual(data["window_days"], 1.157)

    def test_an_invalid_period_raises(self) -> None:
        for period in ((5, 5), (6, 5), (True, 5), ("a", 5), (float("nan"), 5), (1, float("inf"))):
            with self.subTest(period=period), self.assertRaises(ValueError):
                costs.report(now=self.now, roots=[self.root], period=period)

    def test_days_still_counts_up_to_and_including_now(self) -> None:
        write_lines(self.root / "proj" / "now.jsonl", [response(self.now, "n1", "claude-opus-5-5", branch="onnow")])
        data = costs.report(now=self.now, roots=[self.root], days=1.5)
        self.assertIn("onnow", [f["feature"] for f in data["features"]])
        self.assertEqual(data["window_days"], 1.5)


class PeriodsTests(Fixture):
    """Several half open periods in one pass give the reports of the single calls."""

    def setUp(self) -> None:
        super().setUp()
        self.edge = int(self.now) - 5 * DAY
        write_lines(self.root / "proj" / "edge.jsonl", [
            response(self.edge - DAY, "p0", "claude-opus-5-5", branch="early"),
            response(self.edge - 1, "p1", "claude-opus-5-5", branch="before"),
            response(self.edge, "p2", "claude-opus-5-5", branch="onedge"),
            response(self.edge + DAY, "p3", "claude-opus-5-5", branch="later")])
        self.periods = [(self.edge - 7 * DAY, self.edge), (self.edge, int(self.now))]

    def branches(self, data: dict) -> set:
        return {f["feature"] for f in data["features"]}

    def test_each_report_equals_the_single_call(self) -> None:
        both = costs.report_periods(self.periods, now=self.now, roots=[self.root])
        for period, data in zip(self.periods, both):
            single = costs.report(now=self.now, roots=[self.root], period=period)
            self.assertEqual({k: v for k, v in data.items() if k != "files"},
                             {k: v for k, v in single.items() if k != "files"})

    def test_an_entry_on_the_boundary_counts_only_in_the_later_period(self) -> None:
        earlier, later = costs.report_periods(self.periods, now=self.now, roots=[self.root])
        self.assertIn("onedge", self.branches(later))
        self.assertNotIn("onedge", self.branches(earlier))

    def test_the_entry_one_second_before_counts_only_in_the_earlier_period(self) -> None:
        earlier, later = costs.report_periods(self.periods, now=self.now, roots=[self.root])
        self.assertIn("before", self.branches(earlier))
        self.assertNotIn("before", self.branches(later))

    def test_the_reports_share_files_and_generated_at(self) -> None:
        earlier, later = costs.report_periods(self.periods, now=self.now, roots=[self.root])
        self.assertEqual((earlier["files"], earlier["generated_at"]), (later["files"], later["generated_at"]))

    def test_each_log_file_is_read_once(self) -> None:
        from collections import Counter
        reads: Counter = Counter()
        real = costs.sessionlogs.iter_usage

        def counting(path):
            reads[path] += 1
            return real(path)
        with mock.patch("tokentempo.sessionlogs.iter_usage", counting):
            costs.report_periods(self.periods, now=self.now, roots=[self.root])
        self.assertTrue(reads)
        self.assertEqual(max(reads.values()), 1)

    def test_an_invalid_period_raises(self) -> None:
        with self.assertRaises(ValueError):
            costs.report_periods([self.periods[0], (5, 5)], now=self.now, roots=[self.root])


class ReserveTests(TempHomeTestCase):
    """Week factor after a planned consumption (`budget --reserve`, `--reserve-like`, MCP tool `reserve`)."""

    WEEK = 7 * DAY
    PER_HOUR = 1000.0  # weighted tokens per hour in the session history: a typical week is 168000

    def setUp(self) -> None:
        super().setUp()
        from unittest import mock
        self.now = int(time.time())
        self.root = Path(self._tmp.name) / "logs"
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root])
        patcher.start()
        self.addCleanup(patcher.stop)
        language = mock.patch("tokentempo.app.detect_language", return_value="de")  # no real `defaults` call
        language.start()
        self.addCleanup(language.stop)

    def state(self, used: float = 40.0, forecast: float = 80.0, level: str = "onpace", history: bool = True) -> None:
        """Snapshot, budget file and (optionally) session history of a week that is half over."""
        from tokentempo.jsonio import write_json_atomic
        from tokentempo.model import Snapshot, Window
        reset = self.now + self.WEEK // 2
        app.save_snapshot(Snapshot(self.now, "statusline", {"seven_day": Window("seven_day", used, reset)}), None)
        factor = (100 - used) / (forecast - used) if forecast > used else None
        write_json_atomic(paths.budget_file(), {
            "version": 2, "observed_at": self.now, "written_at": self.now, "status": "ok", "plan": None,
            "tightest": "week", "decision_allowed": True, "upgrade_allowed": False,
            "windows": {"week": {"used_pct": used, "forecast_pct": forecast, "factor": factor, "level": level,
                                 "hint": False, "reset_at": reset, "elapsed_pct": 50.0, "confidence": 0.8,
                                 "accuracy": None}, "five": None}})
        if history:
            first = self.now // 3600 - 4 * 168
            values = [self.PER_HOUR] * (self.now // 3600 - first + 1)
            write_json_atomic(paths.session_history_file(),
                              {"generated_at": self.now, "files": 1, "start_hour": first, "values": values})

    def features(self, names: list, responses: int = 100, cwd: str = "/work/app") -> None:
        records = []
        for name in names:
            records += [response(self.now - DAY, f"{cwd}-{name}-{i}", "claude-opus-5-5", branch=name, cwd=cwd)
                        for i in range(responses)]
        write_lines(self.root / "proj" / f"s-{abs(hash(tuple(names)))}.jsonl", records)

    def run_cli(self, *args: str) -> str:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(cli.main(["budget", *args]), 0)
        return buffer.getvalue()

    # --- fixed share

    def test_fixed_share_gives_the_factor_after_using_it(self) -> None:
        self.state(used=40, forecast=80)
        data = json.loads(self.run_cli("--reserve", "10", "--json"))
        self.assertEqual(data["factor"], 1.25)  # (100 - 40 - 10) / (80 - 40)
        self.assertEqual(data["factor_now"], 1.5)
        self.assertEqual((data["reserve_pct"], data["estimate"], data["status"]), (10.0, False, "ok"))

    def test_zero_share_equals_the_current_factor(self) -> None:
        self.state()
        self.assertEqual(json.loads(self.run_cli("--reserve", "0", "--json"))["factor"], 1.5)

    def test_share_beyond_the_room_gives_factor_zero(self) -> None:
        self.state()
        self.assertEqual(json.loads(self.run_cli("--reserve", "70", "--json"))["factor"], 0.0)

    def test_early_in_the_week_gives_no_factor(self) -> None:
        self.state(level="early")
        data = json.loads(self.run_cli("--reserve", "10", "--json"))
        self.assertIsNone(data["factor"])
        self.assertEqual(data["level"], "early")

    def test_no_expected_use_gives_no_factor(self) -> None:
        self.state(used=40, forecast=40)
        self.assertIsNone(json.loads(self.run_cli("--reserve", "10", "--json"))["factor"])

    def test_unknown_budget_gives_no_factor(self) -> None:
        data = json.loads(self.run_cli("--reserve", "10", "--json"))
        self.assertEqual(data["status"], "unknown")
        self.assertIsNone(data["factor"])

    def test_text_output(self) -> None:
        self.state()
        text = self.run_cli("--reserve", "10")
        self.assertIn("Reserve 10 % des Wochenlimits", text)
        self.assertIn("Wochenfaktor danach: 1,25, jetzt 1,5", text)
        self.assertNotIn("Schätzung", text)

    def test_estimate_line_carries_no_control_characters_from_the_branch(self) -> None:
        data = {"estimate": True, "branch": "b\x1b[2J\nfake\u202e", "feature_tokens": 1, "window_days": 14,
                "features_measured": 6, "min_features": 5, "status": "unknown"}
        text = app.reserve_text(data, Config(language="de"))
        self.assertEqual(len(text.splitlines()), 2)  # estimate line plus the unknown-budget line
        self.assertIn("b?[2J?fake?", text.splitlines()[0])
        self.assertIsNone(re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e]", text))

    def test_text_output_in_english(self) -> None:
        from unittest import mock
        self.state()
        with mock.patch("tokentempo.app.detect_language", return_value="en"):
            text = self.run_cli("--reserve", "10")
        self.assertIn("Reserve 10 % of the weekly limit", text)
        self.assertIn("Week factor afterwards: 1.25, now 1.5", text)
        self.assertNotIn("Wochen", text)

    def test_estimate_text_in_both_languages(self) -> None:
        from unittest import mock
        self.state()
        self.features(["f1", "f2", "f3", "f4"])
        german = self.run_cli("--reserve-like", "f1")
        self.assertIn("gemessene Features (mindestens 5)", german)
        self.assertIn("keine Grundlage: kein Zahlenwert.", german)
        with mock.patch("tokentempo.app.detect_language", return_value="en"):
            english = self.run_cli("--reserve-like", "f1")
        self.assertIn("measured features (at least 5)", english)
        self.assertIn("no basis: no figure.", english)
        self.assertNotIn("keine", english)

    def test_estimate_with_a_figure_in_both_languages(self) -> None:
        from unittest import mock
        self.state()
        self.features(["f1", "f2", "f3", "f4", "f5"])
        german = self.run_cli("--reserve-like", "f1")
        self.assertIn("(grobe Schätzung)", german)
        self.assertIn("Anteil: Branch-Tokens ÷ typische Woche (168.000 Tokens", german)
        with mock.patch("tokentempo.app.detect_language", return_value="en"):
            english = self.run_cli("--reserve-like", "f1")
        self.assertIn("(rough estimate)", english)
        self.assertIn("Share: branch tokens ÷ typical week (168,000 tokens", english)

    def test_invalid_share_is_a_parser_error(self) -> None:
        for value in ("-5", "101", "abc", "nan"):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["budget", "--reserve", value])
            self.assertEqual(caught.exception.code, 2)

    def test_options_exclude_each_other_and_need_reserve_like(self) -> None:
        for args in (["--reserve", "5", "--reserve-like", "x"], ["--project", "/p"], ["--days", "3"],
                     ["--reserve", "5", "--days", "3"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["budget", *args])
            self.assertEqual(caught.exception.code, 2)

    def test_empty_reserve_like_is_a_parser_error(self) -> None:
        for value in ("", "  "):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["budget", "--reserve-like", value, "--json"])
            self.assertEqual(caught.exception.code, 2)

    def test_unknown_budget_text_says_so_in_every_path(self) -> None:
        self.features(["f1", "f2", "f3", "f4", "f5"])
        for args in (["--reserve", "5"], ["--reserve-like", "f1"]):
            with self.subTest(args=args):
                text = self.run_cli(*args)
                self.assertIn("Budget unbekannt", text)
                self.assertNotIn("None", text)

    def test_fixed_share_with_project_or_days_is_refused_centrally(self) -> None:
        self.state()
        for kwargs in ({"project": "/p"}, {"days": 3}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                app.reserve(5, **kwargs)

    def test_budget_without_reserve_is_unchanged(self) -> None:
        self.state()
        self.assertEqual(json.loads(self.run_cli("--json")), json.loads(app.budget_json()))

    # --- estimate from a feature branch

    def test_four_features_are_no_basis(self) -> None:
        self.state()
        self.features(["f1", "f2", "f3", "f4"])
        data = json.loads(self.run_cli("--reserve-like", "f1", "--json"))
        self.assertEqual(data["status"], "no_basis")
        self.assertEqual(data["note"], "no basis")
        self.assertEqual(data["features_measured"], 4)
        self.assertIsNone(data["reserve_pct"])
        self.assertIsNone(data["factor"])
        self.assertIn("keine Grundlage", self.run_cli("--reserve-like", "f1"))

    def test_shared_branches_and_missing_branch_do_not_count_as_features(self) -> None:
        self.state()
        self.features(["f1", "f2", "f3", "f4", "main", "HEAD"])
        write_lines(self.root / "proj" / "nobranch.jsonl",
                    [response(self.now - DAY, "nb", "claude-opus-5-5", branch=None)])
        self.assertEqual(json.loads(self.run_cli("--reserve-like", "f1", "--json"))["status"], "no_basis")

    def test_five_features_give_a_rough_estimate(self) -> None:
        self.state(used=40, forecast=80)
        self.features(["f1", "f2", "f3", "f4", "f5"])
        data = json.loads(self.run_cli("--reserve-like", "f1", "--json"))
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["estimate"])
        self.assertEqual(data["note"], "rough estimate")
        self.assertEqual(data["features_measured"], 5)
        self.assertEqual(data["feature_tokens"], 4500.0)  # 100 responses with 45 weighted tokens
        # typical week: 168000 tokens are 40 % of the limit per 84 h of 84000 tokens, so 80 %
        share = 4500.0 / data["typical_week_tokens"] * data["typical_week_pct"]
        self.assertAlmostEqual(data["reserve_pct"], share, places=1)
        self.assertAlmostEqual(data["typical_week_pct"], 80.0, delta=2.0)
        expected = (100 - 40 - data["reserve_pct"]) / (80 - 40)
        self.assertAlmostEqual(data["factor"], expected, places=2)
        text = self.run_cli("--reserve-like", "f1")
        self.assertIn("grobe Schätzung", text)
        self.assertIn("5 gemessene Features", text)

    def test_typical_week_uses_the_calibration_of_a_finished_measured_week(self) -> None:
        from tokentempo.forecasts import store
        from tokentempo.model import Snapshot, Window
        self.state(used=40, forecast=80)
        previous_reset = self.now + self.WEEK // 2 - self.WEEK
        for observed_at, used, resets_at in synthetic_week(previous_reset, 70):
            store().record(Snapshot(observed_at, "statusline", {"seven_day": Window("seven_day", used, resets_at)}))
        self.features(["f1", "f2", "f3", "f4", "f5"])
        data = json.loads(self.run_cli("--reserve-like", "f1", "--json"))
        # 70 % per 168000 tokens of the measured week, not the 80 % the half-used current week would suggest
        self.assertAlmostEqual(data["typical_week_pct"], 70.0, delta=1.0)

    def test_without_calibration_there_is_no_value(self) -> None:
        self.state(history=False)
        self.features(["f1", "f2", "f3", "f4", "f5"])
        data = json.loads(self.run_cli("--reserve-like", "f1", "--json"))
        self.assertEqual(data["status"], "no_calibration")
        self.assertIsNone(data["reserve_pct"])
        self.assertIsNone(data["factor"])
        self.assertTrue(data["estimate"])

    def test_unknown_budget_gives_no_estimate(self) -> None:
        self.features(["f1", "f2", "f3", "f4", "f5"])
        data = json.loads(self.run_cli("--reserve-like", "f1", "--json"))
        self.assertEqual((data["status"], data["reserve_pct"], data["factor"]), ("unknown", None, None))

    def test_branch_not_found_gives_no_value(self) -> None:
        self.state()
        self.features(["f1", "f2", "f3", "f4", "f5"])
        data = json.loads(self.run_cli("--reserve-like", "gibt-es-nicht", "--json"))
        self.assertEqual(data["status"], "branch_not_found")
        self.assertIsNone(data["reserve_pct"])

    def test_branch_in_several_projects(self) -> None:
        self.state()
        self.features(["f1", "f2", "f3", "f4"], cwd="/work/app")
        self.features(["f1", "f5"], responses=50, cwd="/work/other")
        ambiguous = json.loads(self.run_cli("--reserve-like", "f1", "--json"))
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertEqual(ambiguous["projects"], ["/work/app", "/work/other"])
        self.assertIsNone(ambiguous["reserve_pct"])
        chosen = json.loads(self.run_cli("--reserve-like", "f1", "--project", "/work/other", "--json"))
        self.assertEqual((chosen["status"], chosen["feature_tokens"]), ("ok", 2250.0))
        # the working directory decides without an option
        here = app.reserve(like="f1", cwd="/work/app")
        self.assertEqual((here["status"], here["feature_tokens"]), ("ok", 4500.0))
        self.assertEqual(json.loads(self.run_cli("--reserve-like", "f1", "--project", "/nirgends", "--json"))["status"],
                         "branch_not_found")

    def test_days_option_narrows_the_window(self) -> None:
        self.state()
        self.features(["f1", "f2", "f3", "f4", "f5"])
        data = json.loads(self.run_cli("--reserve-like", "f1", "--days", "0.5", "--json"))
        self.assertEqual((data["status"], data["window_days"]), ("no_basis", 0.5))

    def test_whole_days_are_an_int_in_the_reserve(self) -> None:
        self.state()
        self.features(["f1", "f2", "f3", "f4", "f5"])
        data = json.loads(self.run_cli("--reserve-like", "f1", "--days", "7", "--json"))
        self.assertIsInstance(data["window_days"], int)
        self.assertEqual(data["window_days"], 7)

    # --- MCP

    def test_mcp_reserve_equals_command_json(self) -> None:
        self.state()
        self.features(["f1", "f2", "f3", "f4", "f5"])
        for arguments, args in (({"reserve": 10}, ["--reserve", "10"]),
                                ({"branch": "f1"}, ["--reserve-like", "f1"]),
                                ({"branch": "f1", "project": "/work/app", "days": 7},
                                 ["--reserve-like", "f1", "--project", "/work/app", "--days", "7"])):
            with self.subTest(arguments=arguments):
                result = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                     "params": {"name": "reserve", "arguments": arguments}})["result"]
                self.assertFalse(result["isError"])
                self.assertEqual(json.loads(result["content"][0]["text"]),
                                 json.loads(self.run_cli(*args, "--json")))

    def test_mcp_reserve_rejects_invalid_arguments(self) -> None:
        self.state()
        for arguments in ({}, {"reserve": 5, "branch": "f1"}, {"reserve": -1}, {"reserve": 101},
                          {"reserve": "x"}, {"reserve": True}, {"branch": ""}, {"branch": "f1", "days": 0},
                          {"reserve": 5, "days": 30}, {"reserve": 5, "project": "/p"}):
            with self.subTest(arguments=arguments):
                result = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                     "params": {"name": "reserve", "arguments": arguments}})["result"]
                self.assertTrue(result["isError"])

    def test_estimate_does_not_depend_on_the_costs_limit(self) -> None:
        self.state(used=40, forecast=80)
        names = [f"f{i:02d}" for i in range(costs.DEFAULT_LIMIT + 5)]
        self.features(names)
        shown = {f["feature"] for f in json.loads(app.costs_json(now=self.now))["features"]}
        self.assertEqual(len(shown), costs.DEFAULT_LIMIT)
        omitted = names[-1] if names[-1] not in shown else next(n for n in names if n not in shown)
        data = json.loads(self.run_cli("--reserve-like", omitted, "--json"))
        self.assertEqual(data["features_measured"], costs.DEFAULT_LIMIT + 5)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["feature_tokens"], 100 * 45.0)
