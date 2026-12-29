"""Read-only stdio MCP server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from helpers import TempHomeTestCase, WEEK

from tokentempo import app, mcp, paths
from tokentempo.jsonio import write_json_atomic
from tokentempo.model import Snapshot, Window

CLI = Path(__file__).resolve().parent.parent / "src" / "cli.py"


def call(name: str, arguments: "dict | None" = None, msg_id: int = 3) -> dict:
    return mcp.handle({"jsonrpc": "2.0", "id": msg_id, "method": "tools/call",
                       "params": {"name": name, "arguments": arguments or {}}})


def cli_output(*argv: str) -> str:
    import contextlib
    import io
    sys.path.insert(0, str(CLI.parent))
    import cli
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(list(argv))
    return out.getvalue()


def tool_json(response: dict) -> object:
    result = response["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


class ProtocolTests(TempHomeTestCase):
    def test_initialize_announces_tools_and_echoes_known_version(self) -> None:
        response = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                          "clientInfo": {"name": "test", "version": "0"}}})
        self.assertEqual(response["id"], 1)
        result = response["result"]
        self.assertEqual(result["protocolVersion"], "2025-03-26")
        self.assertIn("tools", result["capabilities"])
        self.assertEqual(result["serverInfo"]["name"], "tokentempo")
        self.assertIn("decision_allowed", result["instructions"])

    def test_unknown_protocol_version_gets_the_latest(self) -> None:
        response = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "1999-01-01"}})
        self.assertEqual(response["result"]["protocolVersion"], mcp.PROTOCOL_VERSIONS[0])

    def test_notifications_get_no_answer(self) -> None:
        self.assertIsNone(mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_ping_and_unknown_method(self) -> None:
        self.assertEqual(mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"], {})
        error = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})["error"]
        self.assertEqual(error["code"], -32601)

    def test_tool_list(self) -> None:
        tools = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, {"budget_status", "rhythm", "costs", "reserve", "guard_stats", "baseline_compare"})
        for tool in tools:
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["annotations"]["readOnlyHint"])
        reserve = next(t for t in tools if t["name"] == "reserve")
        self.assertEqual(set(reserve["inputSchema"]["properties"]), {"reserve", "branch", "project", "days"})

    def test_unknown_tool_is_a_protocol_error(self) -> None:
        error = call("delete_everything")["error"]
        self.assertEqual(error["code"], -32602)
        self.assertIn("delete_everything", error["message"])


class ToolTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        now = int(time.time())
        app.save_snapshot(Snapshot(now, "statusline", {"seven_day": Window("seven_day", 50, now + WEEK // 2)}), None)
        # cold start history: activity on two hours, so the rhythm comes from the logs
        hour = now // 3600 - 30
        write_json_atomic(paths.session_history_file(),
                          {"generated_at": now, "files": 1, "start_hour": hour, "values": [5.0, 0.0, 2.5]})

    def test_budget_status_names_the_metering_field(self) -> None:
        self.assertIn("metering", mcp.TOOLS["budget_status"]["description"])

    def test_budget_status_equals_budget_command(self) -> None:
        expected = json.loads(app.budget_json())
        self.assertEqual(expected["status"], "ok")
        self.assertEqual(tool_json(call("budget_status")), expected)

    def test_rhythm_equals_json_export(self) -> None:
        expected = json.loads(app.export_json())["rhythm"]
        self.assertEqual(expected["source"], "logs")
        self.assertEqual(tool_json(call("rhythm")), expected)


    def test_guard_stats_equals_command_json(self) -> None:
        now = time.time()
        with paths.guard_log_file().open("w") as handle:
            for decision, family in (("none", "sonnet"), ("ask", "opus"), (None, "haiku")):
                handle.write(json.dumps({"ts": now - 3600, "decision": decision, "family": family,
                                         "level": "onpace"}) + "\n")
        expected = json.loads(cli_output("guard-stats", "--json"))
        self.assertEqual(expected["starts"], 3)
        self.assertEqual(tool_json(call("guard_stats")), expected)
        self.assertEqual(tool_json(call("guard_stats", {"days": 35})),
                         json.loads(cli_output("guard-stats", "--json", "--days", "35")))
        self.assertEqual(tool_json(call("guard_stats", {"days": 1}))["window_days"], 1)

    def test_guard_stats_rejects_invalid_days_like_the_command(self) -> None:
        self.assertTrue(call("guard_stats", {"days": 36})["result"]["isError"])
        self.assertTrue(call("guard_stats", {"days": 0})["result"]["isError"])


class DeepNestingTests(TempHomeTestCase):
    def test_deeply_nested_json_line_is_a_parse_error_and_the_server_goes_on(self) -> None:
        import io
        deep = "[" * 200000 + "]" * 200000
        ping = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"})
        out = io.StringIO()
        mcp.serve(io.StringIO(deep + "\n" + ping + "\n"), out)
        first, second = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(first["error"]["code"], -32700)
        self.assertEqual(second["id"], 7)

    def test_recursion_error_in_a_tool_is_an_error_result(self) -> None:
        from unittest import mock
        with mock.patch.dict(mcp.TOOLS["rhythm"], {"run": mock.Mock(side_effect=RecursionError("deep"))}):
            result = call("rhythm")["result"]
        self.assertTrue(result["isError"])


class ServerProcessTests(TempHomeTestCase):
    def test_stdio_session_with_system_python(self) -> None:
        """Runs the real command with the oldest supported Python (stdlib only)."""
        python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "budget_status"}},
        ]
        stdin = "\n".join(json.dumps(r) for r in requests) + "\nnot json\n"
        env = dict(os.environ, TOKENTEMPO_HOME=self._tmp.name)
        done = subprocess.run([python, str(CLI), "mcp"], input=stdin, capture_output=True, text=True,
                              env=env, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([r.get("id") for r in lines], [1, 2, None])
        self.assertEqual(tool_json(lines[1]), {"version": 2, "status": "unknown"})
        self.assertEqual(lines[2]["error"]["code"], -32700)
