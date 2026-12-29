"""Command line: help texts and the budget command."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import sys
import time
import unittest
from unittest import mock
from pathlib import Path

from helpers import TempHomeTestCase, WEEK

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app  # noqa: E402
from tokentempo import locking, paths, usagehours  # noqa: E402
from tokentempo.config import Config, load_config, save_config  # noqa: E402
from tokentempo.model import Snapshot, Window  # noqa: E402

COMMANDS = ("statusline", "collect", "json", "bootstrap", "config", "budget", "costs", "guard-stats", "benchmark", "doctor", "mcp", "guard", "setup", "teardown")


def run(*argv: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            cli.main(list(argv))
        except SystemExit:
            pass
    return out.getvalue()


class HelpTests(unittest.TestCase):
    def test_every_command_has_a_help_text(self) -> None:
        overview = run("--help")
        for command in COMMANDS:
            self.assertIn(command, overview)
            text = run(command, "--help")
            self.assertIn(f"usage: tokentempo {command}", text)
            description = text.split("\n\n")[1].strip() if "\n\n" in text else ""
            self.assertTrue(description and not description.startswith("options"), command)


class SetupSwitchTests(unittest.TestCase):
    def passed(self, *argv: str) -> bool:
        from unittest import mock
        from tokentempo import installer
        with mock.patch.object(app, "setup", return_value=installer.Result()) as fake:
            run("setup", *argv)
        return fake.call_args.kwargs["replace_collector"]

    def test_replace_collector_reaches_setup(self) -> None:
        self.assertTrue(self.passed("--replace-collector"))

    def test_without_the_switch_the_collector_is_not_replaced(self) -> None:
        self.assertFalse(self.passed())

    def test_the_help_names_the_switch(self) -> None:
        self.assertIn("--replace-collector", run("setup", "--help"))


class RemovedCommandTests(unittest.TestCase):
    def test_the_menu_and_detail_commands_are_unknown(self) -> None:
        for command in ("menu", "detail"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
                cli.main([command])
            self.assertEqual(raised.exception.code, 2, command)
            self.assertIn("invalid choice", err.getvalue(), command)
            self.assertNotIn(command, run("--help"))


class BudgetCommandTests(TempHomeTestCase):
    def test_without_data_is_unknown(self) -> None:
        self.assertEqual(json.loads(run("budget", "--json")), {"version": 2, "status": "unknown"})

    def test_fresh_state_without_file_is_computed(self) -> None:
        now = int(time.time())
        app.save_snapshot(Snapshot(now, "statusline", {"seven_day": Window("seven_day", 50, now + WEEK // 2)}), None)
        data = json.loads(run("budget", "--json"))
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["tightest"], "week")

    def test_factor_is_null_while_the_week_is_early(self) -> None:
        now = int(time.time())
        app.save_snapshot(Snapshot(now, "statusline", {"seven_day": Window("seven_day", 1, now + int(WEEK * 0.99))}), None)
        week = json.loads(run("budget", "--json"))["windows"]["week"]
        self.assertEqual(week["level"], "early")
        self.assertIsNone(week["factor"])


if __name__ == "__main__":
    unittest.main()


class JsonCommandTests(TempHomeTestCase):
    def test_no_costs_option_gives_null_costs_without_calling_the_report(self) -> None:
        with mock.patch("tokentempo.app.costs_detail") as spy:
            data = json.loads(run("json", "--no-costs"))
        self.assertEqual(spy.call_count, 0)
        self.assertIsNone(data["costs"])
        self.assertEqual(data["version"], 2)

    def test_without_the_option_the_report_is_called(self) -> None:
        with mock.patch("tokentempo.app.costs_detail", return_value=({"x": 1}, None)) as spy:
            data = json.loads(run("json"))
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(data["costs"], {"x": 1})

    def test_an_unknown_entry_in_config_is_ignored(self) -> None:
        removed = "removed_setting"
        paths.config_file().parent.mkdir(parents=True, exist_ok=True)
        paths.config_file().write_text(json.dumps({removed: False, "language": "de"}))
        self.assertEqual(load_config().language, "de")
        with mock.patch("tokentempo.app.costs_detail", return_value=({"x": 1}, None)) as spy:
            data = json.loads(run("json"))
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(data["costs"], {"x": 1})

    def test_config_refuses_an_unknown_setting(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            cli.main(["config", "removed_setting", "true"])
        self.assertIn("unknown setting", str(raised.exception))


class BootstrapCommandTests(TempHomeTestCase):
    def test_a_failed_run_ends_with_code_1(self) -> None:
        for outcome, expected in (("failed", 1), ("busy", 0), ("collected", 0)):
            with mock.patch.object(app, "bootstrap", return_value=outcome) as boot, \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["bootstrap", "--force"]), expected, outcome)
            self.assertEqual((out.getvalue(), boot.call_args.kwargs), (outcome + "\n", {"force": True}))


class ForgetNamesCommandTests(TempHomeTestCase):
    def forget(self) -> "tuple[int, str]":
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["collect", "--forget-names"])
        return code, out.getvalue()

    def setUp(self) -> None:
        super().setUp()
        with contextlib.closing(sqlite3.connect(str(paths.database_file()))) as conn, conn:
            conn.executescript(usagehours.SCHEMA)
            conn.execute("INSERT INTO names (id, text) VALUES (1, 'geheimzweig')")
            conn.execute("INSERT INTO usage_hours (hour, branch) VALUES (?, 1)", (int(time.time()),))

    def names(self) -> list:
        with contextlib.closing(sqlite3.connect(str(paths.database_file()))) as conn:
            return conn.execute("SELECT text FROM names").fetchall()

    def config(self, language: str, collect_names: bool) -> None:
        save_config(Config(language=language, collect_names=collect_names))

    def test_refused_while_names_are_collected(self) -> None:
        for language, word in (("de", "config collect_names off"), ("en", "config collect_names off")):
            self.config(language, True)
            with mock.patch.object(app.usagehours, "forget_names") as forget:
                code, text = self.forget()
            self.assertEqual((code, forget.call_count), (1, 0))
            self.assertIn(word, text)
            self.assertEqual(self.names(), [("geheimzweig",)])

    def test_a_held_lock_ends_with_code_1(self) -> None:
        self.config("en", False)
        with locking.exclusive(paths.usage_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            code, text = self.forget()
        self.assertEqual(code, 1)
        self.assertIn("Nothing was changed", text)
        self.assertEqual(self.names(), [("geheimzweig",)])

    def test_success_names_the_places_where_names_remain(self) -> None:
        for language in ("de", "en"):
            self.config(language, False)
            code, text = self.forget()
            self.assertEqual(code, 0, text)
            for place in ("Claude Code", "costs-cache.json", "guard-log.jsonl", "Time Machine"):
                self.assertIn(place, text)
        self.assertEqual(self.names(), [])

    def test_a_database_error_ends_with_code_1(self) -> None:
        self.config("en", False)
        with mock.patch.object(app.usagehours, "forget_names", side_effect=sqlite3.OperationalError("database\u202e is locked")):
            code, text = self.forget()
        self.assertEqual(code, 1)
        self.assertIn("database? is locked", text)

    def test_not_together_with_force(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            cli.main(["collect", "--force", "--forget-names"])
        self.assertEqual(raised.exception.code, 2)


class GuardStatsCommandTests(TempHomeTestCase):
    def test_json_and_default_window(self) -> None:
        data = json.loads(run("guard-stats", "--json"))
        self.assertEqual((data["starts"], data["window_days"], data["max_days"]), (0, 7, 35))
        self.assertEqual(json.loads(run("guard-stats", "--json", "--days", "35"))["window_days"], 35)

    def test_days_above_the_retention_are_refused(self) -> None:
        for bad in ("36", "0", "abc"):
            with contextlib.redirect_stderr(io.StringIO()):  # argparse writes its error there
                self.assertEqual(run("guard-stats", "--days", bad), "")

    def test_table_without_json(self) -> None:
        self.assertIn("tarts", run("guard-stats"))
