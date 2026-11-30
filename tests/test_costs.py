"""Costs per feature (branch) and per role: sums, privacy, MCP and command output."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from helpers import TempHomeTestCase

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app, costs, mcp, paths  # noqa: E402

DAY = 86400
# weight per response: 10 + 5 + 20 + 0.1 * 100 = 45
USAGE = {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 100}
SECRET = "geheimer Auftragstext"


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def response(ts: float, msg_id: str, model: str, branch: "str | None" = "feat-a", cwd: str = "/work/app",
             sidechain: bool = False) -> dict:
    record = {"timestamp": iso(ts), "requestId": "r-" + msg_id, "cwd": cwd, "isSidechain": sidechain,
              "message": {"id": msg_id, "model": model, "usage": USAGE, "content": SECRET}}
    if branch is not None:
        record["gitBranch"] = branch
    return record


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
        write_meta(agents / "agent-a1.meta.json", "bauer", "sonnet", "toolu_A")
        write_lines(agents / "agent-b1.jsonl", [response(n - DAY, "b1", "claude-opus-5-5", sidechain=True)])
        write_meta(agents / "agent-b1.meta.json", "pruefer", "claude-opus-5-5", "toolu_B")
        write_lines(agents / "agent-c1.jsonl", [response(n - DAY, "c1", "claude-haiku-4-5", sidechain=True)])  # no meta
        guard = [{"ts": n - DAY, "session_id": "s1", "toolUseId": "toolu_A", "subagent_type": "bauer",
                  "model": "sonnet", "family": "sonnet", "lage": "ease", "factor": 1.4},
                 {"ts": n - DAY, "session_id": "s1", "toolUseId": "toolu_B", "subagent_type": "pruefer",
                  "model": "opus", "family": "opus", "lage": "tight", "factor": 0.8}]
        paths.guard_log_file().write_text("\n".join(json.dumps(g) for g in guard) + "\n")
        self.report = costs.report(now=n, roots=[self.root])

    def feature(self, label: str) -> dict:
        found = [f for f in self.report["features"] if f["feature"] == label]
        self.assertEqual(len(found), 1, label)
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
        feat = self.feature("ohne Feature")
        self.assertAlmostEqual(feat["weighted"], 90.0)  # m3 (main) + m4 (HEAD)
        self.assertEqual(feat["kind"], "no_feature")
        self.assertEqual(self.feature("feat-a")["kind"], "feature")

    def test_missing_branch_is_without_branch(self) -> None:
        feat = self.feature("ohne Branch")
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
        self.assertNotIn(SECRET, costs.format_table(self.report))
        self.assertNotIn("Auftragstext", json.dumps(self.report))


class RoleTests(Fixture):
    def test_sums_per_role_and_family_from_meta_and_guard_log(self) -> None:
        bauer = self.role("bauer", "sonnet")
        self.assertAlmostEqual(bauer["weighted"], 90.0)
        self.assertEqual(bauer["agents"], 1)
        self.assertEqual(bauer["lagen"], {"ease": 1})
        pruefer = self.role("pruefer", "opus")
        self.assertAlmostEqual(pruefer["weighted"], 45.0)
        self.assertEqual(pruefer["lagen"], {"tight": 1})
        self.assertEqual(pruefer["raw"]["input_tokens"], 10)

    def test_requested_families_and_factor_median_from_guard_log(self) -> None:
        agents = self.root / "proj" / "s1" / "subagents"
        write_lines(agents / "agent-a2.jsonl", [response(self.now - DAY, "a3", "claude-sonnet-5-5", sidechain=True)])
        write_meta(agents / "agent-a2.meta.json", "bauer", "sonnet", "toolu_A2")
        write_lines(agents / "agent-a3.jsonl", [response(self.now - DAY, "a4", "claude-sonnet-5-5", sidechain=True)])
        write_meta(agents / "agent-a3.meta.json", "bauer", "sonnet", "toolu_A3")
        extra = [{"ts": self.now, "toolUseId": "toolu_A2", "family": "opus", "lage": "ease", "factor": 2.0},
                 {"ts": self.now, "toolUseId": "toolu_A3", "family": "sonnet", "lage": "ease", "factor": None}]
        with paths.guard_log_file().open("a") as handle:
            handle.write("".join(json.dumps(e) + "\n" for e in extra))
        report = costs.report(now=self.now, roots=[self.root])
        bauer = [r for r in report["roles"] if r["role"] == "bauer" and r["family"] == "sonnet"][0]
        self.assertEqual(bauer["requested"], {"opus": 1, "sonnet": 2})
        self.assertAlmostEqual(bauer["factor_median"], 1.7)
        pruefer = [r for r in report["roles"] if r["role"] == "pruefer"][0]
        self.assertEqual(pruefer["requested"], {"opus": 1})
        self.assertAlmostEqual(pruefer["factor_median"], 0.8)

    def test_requested_and_factor_empty_without_log_entry(self) -> None:
        unknown = self.role("unbekannt", "haiku")
        self.assertEqual(unknown["requested"], {})
        self.assertIsNone(unknown["factor_median"])

    def test_subagent_without_meta_is_unknown_role(self) -> None:
        self.assertAlmostEqual(self.role("unbekannt", "haiku")["weighted"], 45.0)

    def test_main_session_is_not_a_role(self) -> None:
        self.assertEqual({r["role"] for r in self.report["roles"]}, {"bauer", "pruefer", "unbekannt"})

    def test_role_from_guard_log_when_meta_has_no_type(self) -> None:
        agents = self.root / "proj" / "s1" / "subagents"
        (agents / "agent-a1.meta.json").write_text(json.dumps({"toolUseId": "toolu_A"}))
        report = costs.report(now=self.now, roots=[self.root])
        self.assertIn(("bauer", "sonnet"), {(r["role"], r["family"]) for r in report["roles"]})

    def test_meta_type_wins_over_guard_log(self) -> None:
        line = {"ts": self.now, "toolUseId": "toolu_A", "subagent_type": "anderer", "family": "opus", "lage": "tight"}
        paths.guard_log_file().write_text(json.dumps(line) + "\n")
        report = costs.report(now=self.now, roots=[self.root])
        roles = {r["role"] for r in report["roles"]}
        self.assertIn("bauer", roles)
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

    def test_table_has_features_and_roles(self) -> None:
        text = self.run_cli()
        for expected in ("feat-a", "ohne Feature", "ohne Branch", "bauer", "pruefer", "opus", "sonnet"):
            self.assertIn(expected, text)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("\u2014", text)

    def test_json_option_and_days(self) -> None:
        data = json.loads(self.run_cli("--json"))
        self.assertEqual(data["window_days"], 14)
        self.assertEqual(json.loads(self.run_cli("--json", "--days", "1.5"))["window_days"], 1.5)
        self.assertNotIn(SECRET, json.dumps(data))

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
