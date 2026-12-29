"""Read-only MCP server on stdio, hand-written JSON-RPC with the standard library.

An MCP SDK would need Python 3.10; the installer only guarantees 3.9 and the stdlib.
Messages are newline-delimited JSON-RPC 2.0. Tools answer with the same JSON as the
matching command, so agents and humans see identical numbers.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable, Dict, Optional, TextIO

from . import __version__, app, costs, guardstats

# Newest first; an unknown requested version gets the newest.
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = (
    "tokentempo reports the Claude subscription budget. Read the factor, not the percentage: factor > 1 means "
    "the window has room left at the current pace, < 1 means it gets tight. Let the budget influence a model "
    "choice only if decision_allowed is true (enough confidence). With status unknown, decide nothing from the "
    "budget. Call estimates estimates. guard_stats looks back: how often the budget guard "
    "held back subagent starts. The skill 'tokentempo' explains every field."
)

_NO_ARGS = {"type": "object", "properties": {}, "additionalProperties": False}
_READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}

_RESERVE_ARGS = {
    "type": "object",
    "properties": {
        "reserve": {"type": "number", "minimum": 0, "maximum": 100,
                    "description": "Share of the weekly limit in percentage points that would be used up."},
        "branch": {"type": "string", "description": "Feature branch whose share is estimated from its tokens."},
        "project": {"type": "string", "description": "Only with branch: project directory (default: the "
                                                      "server's working directory if the branch is ambiguous)."},
        "days": {"type": "number", "exclusiveMinimum": 0, "maximum": costs.MAX_DAYS,
                 "description": "Only with branch: window in days (default 14)."},
    },
    "additionalProperties": False,
}

_COSTS_ARGS = {
    "type": "object",
    "properties": {
        "limit": {"type": "integer", "minimum": 0, "maximum": costs.MAX_LIMIT, "default": costs.DEFAULT_LIMIT,
                  "description": "Most features and roles listed, biggest first (0 = all). Sums are always "
                                 "over everything."},
        "project": {"type": "string", "description": "Only entries of this project directory (including "
                                                      "subdirectories and worktrees)."},
        "branch": {"type": "string", "description": "Only entries of this git branch."},
        "days": {"type": "number", "exclusiveMinimum": 0, "maximum": costs.MAX_DAYS, "default": costs.REPORT_DAYS,
                 "description": "Window in days up to now; fractions work (0.25 = 6 hours)."},
    },
    "additionalProperties": False,
}

_GUARD_STATS_ARGS = {
    "type": "object",
    "properties": {
        "days": {"type": "number", "exclusiveMinimum": 0, "maximum": guardstats.MAX_DAYS,
                 "default": guardstats.DEFAULT_DAYS, "description": "Window in days (default 7, at most 35)."},
    },
    "additionalProperties": False,
}

_COMPARE_ARGS = {
    "type": "object",
    "properties": {
        "days": {"type": "number", "exclusiveMinimum": 0, "maximum": costs.MAX_DAYS,
                 "description": "Window in days (default: the length of the baseline's window)."},
    },
    "additionalProperties": False,
}

TOOLS: Dict[str, Dict[str, Any]] = {
    "budget_status": {
        "description": ("Budget state for agents, same JSON as `tokentempo budget --json`: level and factor per "
                        "window (week, five), tightest window, decision_allowed, upgrade_allowed, confidence; "
                        "`metering` on the week says which usage periods, announced, found after they ended or entered "
                        "by the user (`source` own, lasting ones in `changes`), the forecast takes into account; "
                        "`percent_change` whether a percent brought more or fewer tokens than usual, never why."),
        "run": lambda _args: app.budget_json(),
    },
    "rhythm": {
        "description": ("Usual weekly rhythm as heatmap data, same as \"rhythm\" in `tokentempo json`: matrix "
                        "[weekday Mon=0][local hour], days of data, source 'logs' if estimated from session "
                        "logs. null without data."),
        "run": lambda _args: app.rhythm_json(),
    },
    "costs": {
        "description": ("Token costs of the last `days` days (default 14), same JSON as `tokentempo costs --json`: "
                        "weighted and raw tokens per project and branch (main and shared branches have kind "
                        "no_feature, no branch kind no_branch, both feature null), split by model "
                        "family and main session vs. subagent, plus per role and model family. "
                        "No message content. Compact by default: sums over everything, the biggest "
                        "10 features and roles (features_total / features_omitted say what is left out); use "
                        "days, project, branch and limit for details."),
        "schema": _COSTS_ARGS,
        "run": lambda args: app.costs_json(days=args.get("days", costs.REPORT_DAYS),
                                           limit=args.get("limit", costs.DEFAULT_LIMIT),
                                           project=args.get("project"), branch=args.get("branch")),
    },
    "baseline_compare": {
        "description": ("Model family shares now next to the baseline recorded before agent steering, same JSON as "
                        "`tokentempo costs --compare-baseline --json`: per role (main, subagent) and family the "
                        "share before, now and diff_pp (percentage points), plus both windows. Families on one "
                        "side only count as 0 on the other. status no_baseline or invalid_baseline without a "
                        "usable baseline."),
        "schema": _COMPARE_ARGS,
        "run": lambda args: app.costs_compare_json(app.costs_compare(args.get("days"))),
    },
    "reserve": {
        "description": ("Week factor after a planned consumption, same JSON as `tokentempo budget --reserve N "
                        "--json`. Give either reserve (share of the weekly limit in points) or branch (share "
                        "estimated from that feature branch's tokens; always a rough estimate, \"estimate\": "
                        "true; under 5 measured features: no number). factor is null without a basis."),
        "schema": _RESERVE_ARGS,
        "run": lambda args: app.reserve_json(args.get("reserve"), args.get("branch"), args.get("project"),
                                             args.get("days")),
    },
    "guard_stats": {
        "description": ("How often the budget guard did nothing, hinted or asked at subagent starts, same JSON as "
                        "`tokentempo guard-stats --json`: starts per decision (none, hint, ask, ask_unattended, "
                        "missing for old lines), per requested model family and per level, and decision by family. "
                        "Window days (default 7, at most 35). No task text."),
        "schema": _GUARD_STATS_ARGS,
        "run": lambda args: app.guard_stats_json(args.get("days", guardstats.DEFAULT_DAYS)),
    },
}


def _result(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _text(text: str, is_error: bool = False) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _initialize(params: Dict[str, Any]) -> Dict[str, Any]:
    requested = params.get("protocolVersion")
    version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
    return {"protocolVersion": version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "tokentempo", "version": __version__}, "instructions": INSTRUCTIONS}


def _list_tools() -> Dict[str, Any]:
    return {"tools": [{"name": name, "description": tool["description"], "inputSchema": tool.get("schema", _NO_ARGS),
                       "annotations": _READ_ONLY} for name, tool in TOOLS.items()]}


def _call_tool(msg_id: Any, params: Dict[str, Any]) -> Dict[str, Any]:
    name = params.get("name")
    tool = TOOLS.get(name) if isinstance(name, str) else None
    if tool is None:  # the MCP spec lists unknown tools as a protocol error
        return _error(msg_id, -32602, f"Unknown tool: {name}. Available: {', '.join(TOOLS)}")
    try:
        arguments = params.get("arguments")
        run: Callable[[Dict[str, Any]], str] = tool["run"]
        return _result(msg_id, _text(run(arguments if isinstance(arguments, dict) else {})))
    except Exception as exc:  # a broken data file must not end the session
        return _result(msg_id, _text(f"{name} failed: {exc}", is_error=True))


def handle(message: Any) -> Optional[Dict[str, Any]]:
    """Answer one JSON-RPC message; notifications (no id) get None."""
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
    if "id" not in message:
        return None
    msg_id, method = message["id"], message["method"]
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method == "initialize":
        return _result(msg_id, _initialize(params))
    if method == "ping":
        return _result(msg_id, {})
    if method == "tools/list":
        return _result(msg_id, _list_tools())
    if method == "tools/call":
        return _call_tool(msg_id, params)
    return _error(msg_id, -32601, f"Method not found: {method}")


def serve(stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> None:
    """Read one JSON-RPC message per line until stdin closes."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):  # deep nesting raises RecursionError
            response: Optional[Dict[str, Any]] = _error(None, -32700, "Parse error")
        else:
            response = handle(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
