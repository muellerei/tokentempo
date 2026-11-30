"""Command line: help texts and the budget command."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import time
import unittest
from pathlib import Path

from helpers import TempHomeTestCase, WEEK

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app  # noqa: E402
from tokentempo.model import Snapshot, Window  # noqa: E402

COMMANDS = ("statusline", "collect", "menu", "json", "bootstrap", "detail", "config", "budget", "costs", "mcp")


def run(*argv: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            cli.main(list(argv))
        except SystemExit:
            pass
    return out.getvalue()


class HelpTests(unittest.TestCase):
    def test_every_command_has_a_help_text(self) -> None:  # AK21
        overview = run("--help")
        for command in COMMANDS:
            self.assertIn(command, overview)
            text = run(command, "--help")
            self.assertIn(f"usage: tokentempo {command}", text)
            description = text.split("\n\n")[1].strip() if "\n\n" in text else ""
            self.assertTrue(description and not description.startswith("options"), command)


class BudgetCommandTests(TempHomeTestCase):
    def test_without_data_is_unknown(self) -> None:  # AK2
        self.assertEqual(json.loads(run("budget", "--json")), {"version": 1, "status": "unknown"})

    def test_fresh_state_without_file_is_computed(self) -> None:  # AK28
        now = int(time.time())
        app.save_snapshot(Snapshot(now, "statusline", {"seven_day": Window("seven_day", 50, now + WEEK // 2)}), None)
        data = json.loads(run("budget", "--json"))
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["tightest"], "week")


if __name__ == "__main__":
    unittest.main()
