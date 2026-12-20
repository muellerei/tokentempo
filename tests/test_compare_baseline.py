"""Comparison of the current model shares with baseline.json: computation, command and MCP tool."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import time
from pathlib import Path
from unittest import mock

from helpers import TempHomeTestCase
from test_baseline import write_logs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app, costs, mcp, paths  # noqa: E402


def old_baseline(window_days: int = 14) -> dict:
    """Artificial baseline: main opus 0.3, main haiku 0.2, subagent sonnet 0.5."""
    def fam(share: float) -> dict:
        return {"share": share, "weighted": share * 100}
    return {"files": 3, "generated_at": 1700000000, "since": 1700000000 - window_days * 86400,
            "window_days": window_days, "total_weighted": 100.0, "raw": {},
            "roles": {"main": {"share": 0.5, "weighted": 50.0, "families": {"opus": fam(0.3), "haiku": fam(0.2)}},
                      "subagent": {"share": 0.5, "weighted": 50.0, "families": {"sonnet": fam(0.5)}}}}


def run(*argv: str) -> "tuple[int, str]":
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


class CompareTestCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = Path(self._tmp.name) / "logs"
        write_logs(self.root, time.time())
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root])
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, data: object) -> None:
        paths.baseline_file().parent.mkdir(parents=True, exist_ok=True)
        paths.baseline_file().write_text(data if isinstance(data, str) else json.dumps(data))


class CompareComputeTests(CompareTestCase):
    def test_shares_before_now_and_difference_in_points(self) -> None:
        self.save(old_baseline())
        result = app.costs_compare(now=time.time())
        self.assertEqual(result["status"], "ok")
        main, sub = result["roles"]["main"], result["roles"]["subagent"]
        self.assertEqual((main["before"], main["now"], main["diff_pp"]), (0.5, 0.75, 25.0))
        self.assertEqual((sub["before"], sub["now"], sub["diff_pp"]), (0.5, 0.25, -25.0))
        self.assertEqual(main["families"]["opus"], {"before": 0.3, "now": 0.5, "diff_pp": 20.0})
        self.assertEqual(sub["families"]["sonnet"], {"before": 0.5, "now": 0.25, "diff_pp": -25.0})

    def test_family_on_one_side_only_counts_as_zero_on_the_other(self) -> None:
        self.save(old_baseline())
        main = app.costs_compare(now=time.time())["roles"]["main"]["families"]
        self.assertEqual(main["haiku"], {"before": 0.2, "now": 0.0, "diff_pp": -20.0})  # only before
        self.assertEqual(main["sonnet"], {"before": 0.0, "now": 0.25, "diff_pp": 25.0})  # only now

    def test_difference_is_rounded_like_the_shares(self) -> None:
        data = old_baseline()
        data["roles"]["main"]["families"]["opus"]["share"] = 0.33333
        self.save(data)
        opus = app.costs_compare(now=time.time())["roles"]["main"]["families"]["opus"]
        self.assertEqual(opus["diff_pp"], 16.67)

    def test_windows_default_to_the_baseline_window(self) -> None:
        self.save(old_baseline(window_days=7))
        result = app.costs_compare(now=time.time())
        self.assertEqual(result["current"]["window_days"], 7)
        self.assertEqual(result["baseline"]["window_days"], 7)
        self.assertEqual(result["baseline"]["since"], 1700000000 - 7 * 86400)
        self.assertEqual(app.costs_compare(days=3, now=time.time())["current"]["window_days"], 3)

    def test_same_computation_as_the_baseline_command(self) -> None:
        self.save(old_baseline())
        now = time.time()
        with mock.patch("tokentempo.costs.baseline", wraps=costs.baseline) as spy:
            app.costs_compare(now=now)
        spy.assert_called_once()

    def test_invalid_days_are_rejected_centrally(self) -> None:
        self.save(old_baseline())
        for days in (0, -1, costs.MAX_DAYS + 1, True, "7"):
            with self.subTest(days=days), self.assertRaises(ValueError):
                app.costs_compare(days=days)

    def test_missing_baseline(self) -> None:
        self.assertEqual(app.costs_compare()["status"], "no_baseline")

    def test_broken_baseline(self) -> None:
        broken = ["{not json", "[]", "{}", json.dumps({**old_baseline(), "roles": []}),
                  json.dumps({**old_baseline(), "window_days": 0}),
                  json.dumps({**old_baseline(), "window_days": "14"}),
                  json.dumps({**old_baseline(), "since": None}),
                  json.dumps({**old_baseline(), "roles": {"main": {"families": {"opus": {"share": "x"}}}}})]
        for text in broken:
            with self.subTest(text=text[:40]):
                self.save(text)
                self.assertEqual(app.costs_compare()["status"], "invalid_baseline")


class CompareCommandTests(CompareTestCase):
    def test_json_equals_mcp(self) -> None:
        self.save(old_baseline())
        code, out = run("costs", "--compare-baseline", "--json")
        self.assertEqual(code, 0)
        response = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "baseline_compare", "arguments": {}}})
        result = response["result"]
        self.assertFalse(result.get("isError"), result)
        expected, got = json.loads(out), json.loads(result["content"][0]["text"])
        for data in (expected, got):
            data["current"].pop("generated_at"), data["current"].pop("since")
        self.assertEqual(got, expected)
        self.assertEqual(expected["roles"]["main"]["diff_pp"], 25.0)

    def test_mcp_days(self) -> None:
        self.save(old_baseline())
        response = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "baseline_compare", "arguments": {"days": 3}}})
        self.assertEqual(json.loads(response["result"]["content"][0]["text"])["current"]["window_days"], 3)
        for days in (0, costs.MAX_DAYS + 1):
            bad = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "baseline_compare", "arguments": {"days": days}}})
            self.assertTrue(bad["result"]["isError"])

    def test_table(self) -> None:
        self.save(old_baseline())
        with mock.patch("tokentempo.app.detect_language", return_value="de"):  # not the system language
            code, out = run("costs", "--compare-baseline")
        self.assertEqual(code, 0)
        self.assertIn("Baseline", out)
        self.assertIn("Hauptsitzung", out)
        self.assertRegex(out, r"opus\s+30,0 %\s+50,0 %\s+\+20,0")
        self.assertRegex(out, r"haiku\s+20,0 %\s+0,0 %\s+-20,0")
        with mock.patch("tokentempo.app.detect_language", return_value="en"):
            self.assertRegex(run("costs", "--compare-baseline")[1], r"opus\s+30\.0 %\s+50\.0 %\s+\+20\.0")

    def test_tiny_difference_shows_without_minus_sign(self) -> None:
        data = old_baseline()
        data["roles"]["main"]["families"]["opus"]["share"] = 0.4999
        self.save(data)
        with mock.patch("tokentempo.app.detect_language", return_value="de"):  # not the system language
            out = run("costs", "--compare-baseline")[1]
        self.assertNotIn("-0,0", out)
        self.assertRegex(out, r"opus\s+50,0 %\s+50,0 %\s+0,0")

    def test_without_baseline_gives_a_message_and_exit_1(self) -> None:
        code, out = run("costs", "--compare-baseline")
        self.assertEqual(code, 1)
        self.assertIn("costs --baseline", out)
        code, out = run("costs", "--compare-baseline", "--json")
        self.assertEqual((code, json.loads(out)), (1, {"status": "no_baseline"}))

    def test_broken_baseline_gives_a_message_and_exit_1(self) -> None:
        self.save("{not json")
        code, out = run("costs", "--compare-baseline")
        self.assertEqual(code, 1)
        self.assertIn("--force", out)
        self.assertEqual(json.loads(run("costs", "--compare-baseline", "--json")[1])["status"], "invalid_baseline")

    def test_days_option(self) -> None:
        self.save(old_baseline())
        self.assertEqual(json.loads(run("costs", "--compare-baseline", "--json", "--days", "3")[1])
                         ["current"]["window_days"], 3)

    def test_days_option_equals_mcp_days_as_text(self) -> None:
        self.save(old_baseline())
        _, out = run("costs", "--compare-baseline", "--json", "--days", "7")
        response = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "baseline_compare", "arguments": {"days": 7}}})
        got = json.loads(response["result"]["content"][0]["text"])
        self.assertEqual(json.loads(out)["current"]["window_days"], 7)
        self.assertIn('"window_days": 7}', out)
        self.assertIsInstance(json.loads(out)["current"]["window_days"], int)
        self.assertIsInstance(got["current"]["window_days"], int)

    def test_command_computes_once(self) -> None:
        self.save(old_baseline())
        for args in ([], ["--json"]):
            with self.subTest(args=args), mock.patch("tokentempo.costs.baseline",
                                                     wraps=costs.baseline) as spy:
                run("costs", "--compare-baseline", *args)
                self.assertEqual(spy.call_count, 1)

    def test_invalid_combinations_are_parser_errors(self) -> None:
        for args in (["--limit", "5"], ["--project", "/p"], ["--branch", "x"], ["--baseline"], ["--force"],
                     ["--days", "0"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cli.main(["costs", "--compare-baseline", *args])
            self.assertEqual(caught.exception.code, 2)
