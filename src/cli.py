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
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tokentempo import app  # noqa: E402


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(prog="tokentempo")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("statusline")
    collect = sub.add_parser("collect")
    collect.add_argument("--force", action="store_true")
    sub.add_parser("menu")
    sub.add_parser("json")
    boot = sub.add_parser("bootstrap")
    boot.add_argument("--force", action="store_true")
    detail = sub.add_parser("detail")
    detail.add_argument("--open", action="store_true")
    config = sub.add_parser("config")
    config.add_argument("key")
    config.add_argument("value")
    args = parser.parse_args(argv)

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
    return 0


if __name__ == "__main__":
    sys.exit(main())
