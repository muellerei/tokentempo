#!/usr/bin/env python3
"""Command line entry point for tokentempo.

Subcommands:
  statusline        read Claude Code statusline JSON from stdin, print status text
  collect [--force] run one background collector cycle (launchd)
  menu              print SwiftBar menu
  json              print all data as JSON (desktop app)
  bootstrap         rebuild a start history from Claude Code session logs
  detail [--open]   render the HTML detail view
  config KEY VALUE  change a setting
  budget --json     print the budget state for agents (budget.json, schema in docs/cli.md)
  costs --baseline  record model family shares of the last 14 days before agent steering
  mcp               read-only MCP server on stdio (tools budget_status, rhythm)
  guard             PreToolUse hook for Agent: hint or question when the budget is tight
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _guard() -> int:
    """The agent hook runs before anything else is imported: any failure, even a broken install, exits 0 silently."""
    try:
        raw = sys.stdin.read()
        from tokentempo import guard
        out = guard.run(raw)
        if out:
            print(out)
    except BaseException:  # noqa: BLE001 - fail open, a hook must never block Claude Code
        pass
    return 0


def main(argv: "list[str] | None" = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments == ["guard"]:
        return _guard()
    from tokentempo import app, mcp

    parser = argparse.ArgumentParser(prog="tokentempo", description="Claude subscription usage and forecast.")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name: str, text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=text, description=text)

    command("statusline", "Read Claude Code statusline JSON from stdin, record it, print the statusline text.")
    collect = command("collect", "Run one background collector cycle (started by launchd).")
    collect.add_argument("--force", action="store_true", help="ignore the backoff and poll now")
    command("menu", "Print the SwiftBar menu.")
    command("json", "Print all data as JSON (used by the desktop app).")
    boot = command("bootstrap", "Rebuild a start history from the Claude Code session logs.")
    boot.add_argument("--force", action="store_true", help="rebuild even if a history exists")
    detail = command("detail", "Render the HTML detail view.")
    detail.add_argument("--open", action="store_true", help="open it in the browser")
    config = command("config", "Change a setting in config.json (see docs/einstellungen.md).")
    config.add_argument("key", help="setting name")
    config.add_argument("value", help="new value; lists comma separated, 'none' empties them")
    budget = command("budget", "Print the budget state for agents (budget.json, schema in docs/cli.md).")
    budget.add_argument("--json", action="store_true", help="JSON output (the only format for now)")
    costs_cmd = command("costs", "Token costs from the Claude Code session logs (no message content is read).")
    costs_cmd.add_argument("--baseline", action="store_true",
                           help="record model family shares (main session, subagents) of the last 14 days")
    costs_cmd.add_argument("--force", action="store_true", help="overwrite an existing baseline")
    command("mcp", f"Run the read-only MCP server on stdio (tools: {', '.join(mcp.TOOLS)}; see docs/cli.md).")
    command("guard", "PreToolUse hook for Agent: reads the hook JSON from stdin, prints a hint or a question when "
                     "the budget is tight (see docs/installation.md). Always exits 0.")
    args = parser.parse_args(arguments)

    if args.command == "statusline":
        print(app.handle_statusline(sys.stdin.read()))
    elif args.command == "collect":
        print(app.collect(force=args.force))
    elif args.command == "menu":
        print(app.menu())
    elif args.command == "bootstrap":
        print(app.bootstrap(force=args.force))
    elif args.command == "json":
        print(app.export_json())
    elif args.command == "detail":
        print(app.detail(open_in_browser=args.open))
    elif args.command == "config":
        print(app.set_config(args.key, args.value))
    elif args.command == "budget":
        print(app.budget_json())
    elif args.command == "mcp":
        mcp.serve()
    elif args.command == "guard":
        return _guard()
    elif args.command == "costs":
        if not args.baseline:
            parser.error("costs: only --baseline is available for now")
        code, text = app.costs_baseline(force=args.force)
        print(text)
        return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
