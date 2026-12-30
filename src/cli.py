#!/usr/bin/env python3
"""Command line entry point for tokentempo.

Subcommands:
  statusline        read Claude Code statusline JSON from stdin, print status text
  collect [--force] run one background collector cycle (launchd)
  collect --forget-names  remove the stored names from the usage per hour
  json              print all data as JSON (desktop app)
  bootstrap         read the Claude Code session logs now and write the hourly history
  config KEY VALUE  change a setting
  metering          announced periods, your own entries and detected periods
  metering add --from T [--to T] (--factor F | --ignore)   say yourself how usage counted
  metering remove --from T                                  remove your entry that begins then
  budget --json     print the budget state for agents (budget.json, schema in docs/cli.md)
  budget --reserve N | --reserve-like BRANCH   week factor after using N % of the weekly limit
  costs [--json]    token costs per feature (branch) and per agent role
  costs --baseline  record model family shares of the last 14 days before agent steering
  costs --compare-baseline  current model family shares next to the baseline
  mcp               read-only MCP server on stdio (tools budget_status, rhythm, costs, baseline_compare, reserve, guard_stats)
  guard-stats [--days N] [--json]  how often the guard held back subagent starts (last 7 days by default)
  benchmark [--json]  how well each rule of the weekly forecast would have hit, from measured weeks and logs
  doctor [--json]   check the setup (hook, permission, MCP, statusline, skill, budget file); exit 1 on an error
  setup [--origin PATH] [--no-statusline] [--guard] [--mcp] [--skill-link] [--replace-collector] [--core-only] [--dry-run]
        copy, wrapper, collector, statusline; the switches add the guard hook, the MCP server, the skill link
  teardown [--purge] [--dry-run]  undo setup (the usage history stays unless --purge)
  guard             PreToolUse hook for Agent: hint or question when the budget is tight
"""

from __future__ import annotations

import argparse
import json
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


def _days_up_to(maximum: "float | None" = None):
    """argparse type for a window length in days; the check itself is costs.check_days."""
    def parse(text: str) -> float:
        from tokentempo import costs
        try:
            return costs.check_days(float(text), costs.MAX_DAYS if maximum is None else maximum)
        except ValueError:
            raise argparse.ArgumentTypeError(f"invalid number of days: {text}") from None
    return parse


_positive_days = _days_up_to()


def _share(text: str) -> float:
    from tokentempo import budget
    try:
        return budget.parse_share(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def main(argv: "list[str] | None" = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments == ["guard"]:
        return _guard()
    from tokentempo import app, costs, guardstats, mcp

    parser = argparse.ArgumentParser(prog="tokentempo", description="Claude subscription usage and forecast.")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name: str, text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=text, description=text)

    command("statusline", "Read Claude Code statusline JSON from stdin, record it, print the statusline text.")
    collect = command("collect", "Run one background collector cycle (started by launchd).")
    collect_mode = collect.add_mutually_exclusive_group()
    collect_mode.add_argument("--force", action="store_true", help="ignore the backoff and poll now")
    collect_mode.add_argument("--forget-names", action="store_true",
                              help="instead of a cycle: remove the stored names of projects, branches and so on from "
                                   "the usage per hour, the numbers stay (needs config collect_names off)")
    json_cmd = command("json", "Print all data as JSON (used by the desktop app).")
    json_cmd.add_argument("--no-costs", action="store_true", help="skip the cost reports (\"costs\" and \"costs_previous\" are null)")
    boot = command("bootstrap", "Read the Claude Code session logs now, however far behind, and write the hourly "
                                "history of the forecast (the collector does this once an hour).")
    boot.add_argument("--force", action="store_true", help="read all logs again, not only what is new; no hour shrinks")
    config = command("config", "Change a setting in config.json (see docs/settings.md).")
    config.add_argument("key", help="setting name")
    config.add_argument("value", help="new value; lists comma separated, 'none' empties them")
    meter = command("metering", "Show the announced periods, your own entries and the detected periods, or change "
                                "your entries (see docs/forecast.md). Worth it after a switch to a smaller plan: "
                                "with a quarter of the old limit the forecast of that week was 12 points off "
                                "instead of 28. After a switch to a larger plan an entry helps in the first week only.")
    actions = meter.add_subparsers(dest="action", metavar="ACTION")
    add = actions.add_parser("add", help="add an entry of your own", description=(
        "Add an entry. With --to it counts in its hours instead of the announced periods; without, it is a lasting "
        "change (limit, plan) and counts on top. Times are local unless they name an offset "
        "(2027-02-03T14:00 or 2027-02-03T14:00+01:00) and are rounded to the full hour."))
    add.add_argument("--from", dest="start", required=True, metavar="TIME", help="start of the entry")
    add.add_argument("--to", dest="end", default=None, metavar="TIME", help="end; without it the change lasts")
    add.add_argument("--factor", default=None, metavar="F",
                     help="how much usage counts against before, 0.05 to 20 (4: four times as much, as with a "
                          "quarter of the old limit; 1: an announced period did not apply)")
    add.add_argument("--ignore", action="store_true",
                     help="only switch off the report of detected periods from --from to --to; the forecast stays")
    remove = actions.add_parser("remove", help="remove an entry of your own",
                                description="Remove your entry that begins at TIME.")
    remove.add_argument("--from", dest="start", required=True, metavar="TIME", help="start of the entry")
    budget = command("budget", "Print the budget state for agents (budget.json, schema in docs/cli.md). "
                               "With --reserve or --reserve-like: the week factor after a planned consumption.")
    budget.add_argument("--json", action="store_true",
                        help="JSON output (the only format of the plain budget state; with --reserve or --reserve-like instead of text)")
    reserve = budget.add_mutually_exclusive_group()
    reserve.add_argument("--reserve", type=_share, default=None, metavar="PERCENT",
                         help="week factor that would remain after using PERCENT points (0 to 100) of the weekly limit")
    reserve.add_argument("--reserve-like", default=None, metavar="BRANCH",
                         help="like --reserve, with the share estimated from the tokens of a feature branch "
                              "(rough estimate, needs 5 measured features in the window)")
    budget.add_argument("--project", default=None, metavar="PATH",
                        help="with --reserve-like: only this project (default: the current directory if the "
                             "branch exists in several projects)")
    budget.add_argument("--days", type=_positive_days, default=None, metavar="N",
                        help="with --reserve-like: length of the window in days (default 14; about 6 s per 14 days)")
    costs_cmd = command("costs", "Token costs from the Claude Code session logs per project and branch (feature) "
                                 "and per agent role, split by model family and main session vs. subagent. "
                                 "No message content is read.")
    costs_cmd.add_argument("--json", action="store_true", help="JSON output instead of the tables")
    costs_cmd.add_argument("--days", type=_positive_days, default=None, metavar="N",
                           help="length of the window in days (default 14; not with --baseline)")
    costs_cmd.add_argument("--limit", type=int, default=None, metavar="N",
                           help=f"most features and roles listed, biggest first (default {costs.DEFAULT_LIMIT}, "
                                "0 = all); sums are always over everything")
    costs_cmd.add_argument("--project", default=None, metavar="PATH",
                           help="only this project directory (including subdirectories and worktrees)")
    costs_cmd.add_argument("--branch", default=None, metavar="BRANCH", help="only this git branch")
    costs_cmd.add_argument("--baseline", action="store_true",
                           help="record model family shares (main session, subagents) of the last 14 days")
    costs_cmd.add_argument("--force", action="store_true", help="with --baseline: overwrite an existing baseline")
    costs_cmd.add_argument("--compare-baseline", action="store_true",
                           help="show the current model family shares next to the baseline (window: the baseline's "
                                "own length unless --days; only with --days and --json)")
    stats = command("guard-stats", "How often the budget guard did nothing, hinted or asked at subagent starts, "
                                   "per requested model family and level (from guard-log.jsonl, no task text).")
    stats.add_argument("--json", action="store_true", help="JSON output instead of the table")
    stats.add_argument("--days", type=_days_up_to(guardstats.MAX_DAYS), default=None, metavar="N",
                       help=f"length of the window in days (default {guardstats.DEFAULT_DAYS}, "
                            f"at most {guardstats.MAX_DAYS})")
    bench = command("benchmark", "Replay the weekly forecast on the measured weeks and session logs without looking "
                                  "ahead: mean error per rule and day, how often the upper band edge held, a hint "
                                  "if another blend exponent fits better, and the share of use in jumps.")
    bench.add_argument("--json", action="store_true", help="JSON output instead of the table")
    doctor = command("doctor", "Check the setup: hook for Agent, permission, MCP server, guard switch, budget.json, "
                               "statusline, skill link, guard log, log retention, usage per hour, own entries, config.json, "
                               "install record, Claude Code folder. Read only; exit 1 on an error, 0 on ok or warnings.")
    doctor.add_argument("--json", action="store_true", help="JSON output instead of the table")
    setup = command("setup", "Install tokentempo for this user: copy of the core, wrapper, install record, "
                             "collector (launchd) and statusline; the switches --guard, --mcp and --skill-link add "
                             "the guard hook, the MCP server and the skill link. Run again to update; unchanged "
                             "steps write nothing.")
    setup.add_argument("--origin", default=None, metavar="PATH",
                       help="folder with src/cli.py to copy from (default: where this core runs from)")
    setup.add_argument("--no-statusline", action="store_true", help="leave Claude Code's settings.json alone")
    setup.add_argument("--guard", action="store_true", help="add the PreToolUse hook for Agent (the budget guard)")
    setup.add_argument("--mcp", action="store_true",
                       help="register the MCP server with `claude mcp add --scope user` (it gives every connected "
                            "agent the project paths of your projects)")
    setup.add_argument("--skill-link", action="store_true", help="link ~/.claude/skills/tokentempo to the skill")
    setup.add_argument("--replace-collector", action="store_true",
                       help="take over the collector job another installation loaded under the same label")
    setup.add_argument("--core-only", action="store_true", help="only replace the program files and the record")
    setup.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    teardown = command("teardown", "Remove what setup installed (login item, statusline, hook, MCP entry, skill link, collector, copy, "
                                   "wrapper). "
                                   "The usage history stays unless --purge is given.")
    teardown.add_argument("--purge", action="store_true", help="also delete the data folder, the app and its own data")
    teardown.add_argument("--dry-run", action="store_true", help="show what would be removed, remove nothing")
    command("mcp", f"Run the read-only MCP server on stdio (tools: {', '.join(mcp.TOOLS)}; see docs/cli.md).")
    command("guard", "PreToolUse hook for Agent: reads the hook JSON from stdin, prints a hint or a question when "
                     "the budget is tight (see docs/installation.md). Always exits 0.")
    args = parser.parse_args(arguments)

    if args.command == "statusline":
        print(app.handle_statusline(sys.stdin.read()))
    elif args.command == "collect":
        if args.forget_names:
            code, text = app.forget_names()
            print(text)
            return code
        print(app.collect(force=args.force))
    elif args.command == "bootstrap":
        outcome = app.bootstrap(force=args.force)
        print(app.unreachable_text() if outcome == "unreachable" else outcome)
        return 1 if outcome == "failed" else 0
    elif args.command == "json":
        print(app.export_json(costs=not args.no_costs))
    elif args.command == "config":
        print(app.set_config(args.key, args.value))
    elif args.command == "metering":
        if args.action is None:
            print(app.metering_text())
            return 0
        code, text = (app.metering_add(args.start, args.end, args.factor, args.ignore) if args.action == "add"
                      else app.metering_remove(args.start))
        print(text)
        return code
    elif args.command == "budget":
        if args.reserve is None and args.reserve_like is None:
            if args.project is not None or args.days is not None:
                parser.error("budget: --project and --days only go with --reserve-like")
            print(app.budget_json())
        else:
            try:
                result = app.reserve(args.reserve, args.reserve_like, args.project, args.days)
            except ValueError as exc:
                parser.error(f"budget: {exc}")
            print(json.dumps(result, ensure_ascii=False) if args.json else app.reserve_text(result))
    elif args.command == "guard-stats":
        days = args.days if args.days is not None else guardstats.DEFAULT_DAYS
        print(app.guard_stats_json(days) if args.json else app.guard_stats_text(days=days))
    elif args.command == "benchmark":
        print(app.benchmark_json() if args.json else app.benchmark_text())
    elif args.command == "doctor":
        code, text = app.doctor(as_json=args.json)
        print(text)
        return code
    elif args.command in ("setup", "teardown"):
        result = (app.setup(args.origin, args.no_statusline, args.core_only, args.dry_run, guard=args.guard,
                            mcp=args.mcp, skill_link=args.skill_link, replace_collector=args.replace_collector) if args.command == "setup"
                  else app.teardown(args.purge, args.dry_run))
        for line in result.lines:
            print(line.text, file=sys.stderr if line.err else sys.stdout)
        return result.code
    elif args.command == "mcp":
        mcp.serve()
    elif args.command == "costs":
        if args.compare_baseline:
            if args.baseline or args.force or (args.limit, args.project, args.branch) != (None, None, None):
                parser.error("costs: --compare-baseline compares everything with the baseline, only --days and "
                             "--json go with it")
            result = app.costs_compare(args.days)
            print(app.costs_compare_json(result) if args.json else app.costs_compare_text(result))
            return 0 if result["status"] == "ok" else 1
        if args.baseline:
            if args.days is not None or args.json or (args.limit, args.project, args.branch) != (None, None, None):
                parser.error("costs: --baseline has a fixed window and its own output, no --days, --json, "
                             "--limit, --project or --branch")
            code, text = app.costs_baseline(force=args.force)
            print(text)
            return code
        if args.force:
            parser.error("costs: --force only goes with --baseline")
        days = args.days if args.days is not None else costs.REPORT_DAYS
        options = {"limit": args.limit if args.limit is not None else costs.DEFAULT_LIMIT,
                   "project": args.project, "branch": args.branch}
        try:
            print(app.costs_json(days=days, **options) if args.json else app.costs_text(days=days, **options))
        except ValueError as exc:
            parser.error(f"costs: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
