"""Command line: help texts and the budget command."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest import mock
from pathlib import Path

from helpers import TempHomeTestCase, WEEK, save_config

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app  # noqa: E402
from tokentempo import locking, metering, ownentries, paths, usagehours  # noqa: E402
from tokentempo.jsonio import write_json_atomic  # noqa: E402
from tokentempo.config import Config, load_config  # noqa: E402
from tokentempo.model import Snapshot, Window  # noqa: E402

COMMANDS = ("statusline", "collect", "json", "bootstrap", "config", "budget", "costs", "guard-stats", "benchmark", "doctor", "mcp", "guard", "metering", "setup", "teardown")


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
        self.assertEqual(data["costs"]["x"], 1)

    def test_a_damaged_config_is_refused_with_exit_1_and_stays(self) -> None:
        paths.config_file().write_text('{"language": "de",,}')
        script = Path(__file__).resolve().parent.parent / "src" / "cli.py"
        done = subprocess.run([sys.executable, str(script), "config", "language", "en"], capture_output=True,
                              text=True, check=False)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("tokentempo doctor", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(paths.config_file().read_text(), '{"language": "de",,}')

    def test_an_unknown_word_for_a_switch_ends_with_exit_1(self) -> None:
        script = Path(__file__).resolve().parent.parent / "src" / "cli.py"
        done = subprocess.run([sys.executable, str(script), "config", "agent_guard_enabled", "onn"],
                              capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("on or off expected", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse(paths.config_file().exists())

    def test_an_unknown_entry_in_config_is_ignored(self) -> None:
        removed = "removed_setting"
        paths.config_file().parent.mkdir(parents=True, exist_ok=True)
        paths.config_file().write_text(json.dumps({removed: False, "language": "de"}))
        self.assertEqual(load_config().language, "de")
        with mock.patch("tokentempo.app.costs_detail", return_value=({"x": 1}, None)) as spy:
            data = json.loads(run("json"))
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(data["costs"]["x"], 1)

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
            for place in ("Claude Code", "guard-log.jsonl", "Time Machine"):
                self.assertIn(place, text)
            self.assertNotIn("costs-cache.json", text)  # it is removed, so no name remains there
        self.assertEqual(self.names(), [])

    def test_the_costs_cache_goes_with_the_names(self) -> None:
        self.config("en", False)
        paths.costs_cache_file().write_text('{"current": "geheimzweig"}')
        code, text = self.forget()
        self.assertEqual(code, 0, text)
        self.assertNotIn("geheimzweig", paths.costs_cache_file().read_text())

    def test_the_costs_cache_goes_without_a_history_too(self) -> None:
        self.config("en", False)
        paths.database_file().unlink()
        paths.costs_cache_file().write_text('{"current": "geheimzweig"}')
        code, text = self.forget()
        self.assertEqual(code, 0, text)
        self.assertIn("no history", text)
        self.assertNotIn("geheimzweig", paths.costs_cache_file().read_text())

    def test_the_costs_cache_stays_when_nothing_is_changed(self) -> None:
        def busy() -> "tuple[int, str]":
            with locking.exclusive(paths.usage_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
                return self.forget()

        def database_error() -> "tuple[int, str]":
            with mock.patch.object(app.usagehours, "forget_names", side_effect=sqlite3.OperationalError("locked")):
                return self.forget()

        for case, names_on, run_forget in (("names on", True, self.forget), ("busy", False, busy),
                                           ("database error", False, database_error)):
            with self.subTest(case):
                self.config("en", names_on)
                paths.costs_cache_file().write_text("kept")
                self.assertEqual(run_forget()[0], 1)
                self.assertEqual(paths.costs_cache_file().read_text(), "kept")

    def test_a_costs_cache_that_cannot_be_removed_ends_with_code_1(self) -> None:
        self.config("en", False)
        paths.costs_cache_file().mkdir()  # unlink raises an OSError on a folder
        code, text = self.forget()
        self.assertEqual(code, 1)
        self.assertIn("could not be removed completely", text)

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


class MeteringCommandTests(TempHomeTestCase):
    """`metering`, `metering add`, `metering remove`."""

    def setUp(self) -> None:
        super().setUp()
        self.zone("Europe/Berlin")
        save_config(Config(language="en"))

    def zone(self, name: str) -> None:
        old = os.environ.get("TZ")

        def restore() -> None:
            os.environ.pop("TZ", None) if old is None else os.environ.update(TZ=old)
            time.tzset()

        os.environ["TZ"] = name
        time.tzset()
        self.addCleanup(restore)

    def run_cli(self, *arguments: str) -> "tuple[int, str]":
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["metering", *arguments])
        return code, out.getvalue()

    def add(self, *arguments: str) -> str:
        code, text = self.run_cli("add", *arguments)
        self.assertEqual(code, 0, text)
        return text

    def stored(self) -> list:
        return [(e.start, e.end, e.factor, e.ignore) for e in ownentries.load()]

    def test_add_list_and_remove(self) -> None:
        self.add("--from", "2027-02-03T14:00", "--factor", "4")
        self.add("--from", "2027-01-05T10:00", "--to", "2027-01-07T10:00", "--factor", "0,5")
        self.add("--from", "2027-01-08", "--to", "2027-01-09", "--ignore")
        self.assertEqual(self.stored(), [(1799139600, 1799312400, 0.5, False), (1799362800, 1799449200, None, True),
                                         (1801659600, None, 4.0, False)])
        for language, words in (("en", ("Your entries", "lasting", "2027-02-03 14:00", "factor 0.5")),
                                ("de", ("Eigene Einträge", "dauerhaft", "2027-02-03 14:00", "Faktor 0,5"))):
            save_config(Config(language=language))
            code, text = self.run_cli()
            self.assertEqual(code, 0)
            for word in words:
                self.assertIn(word, text)
            self.assertNotIn("metering.", text.replace("metering.json", ""))
        code, text = self.run_cli("remove", "--from", "2027-02-03T14:00")
        self.assertEqual((code, len(self.stored())), (0, 2), text)

    def test_local_time_rounded_to_the_full_hour_or_with_an_offset(self) -> None:
        for given, expected in (("2027-02-03T14:00", 1801659600), ("2027-02-03 14:29", 1801659600),
                                ("2027-02-03T13:30", 1801659600), ("2027-02-03T13:00Z", 1801659600),
                                ("2027-02-03T15:00+02:00", 1801659600), ("2027-02-03T14", 1801659600),
                                ("2027-10-31T02:00", 1824940800),         # twice: the earlier one
                                ("2027-10-31T02:00+01:00", 1824944400),
                                ("2027-03-28T02:00", 1806195600),         # skipped: 03:00
                                # a date alone means 00:00 in the zone it names
                                ("2027-02-03", 1801609200), ("2027-02-03+01:00", 1801609200),
                                ("2027-02-03+02:00", 1801605600), ("2027-02-03-05:00", 1801630800),
                                ("2027-02-03Z", 1801612800)):
            with self.subTest(given=given):
                paths.metering_file().unlink(missing_ok=True)
                self.add("--from", given, "--factor", "4")
                self.assertEqual(self.stored()[0][0], expected)
        for entry in ("2027-10-31T02:00", "2027-10-31T02:00+01:00"):
            paths.metering_file().unlink(missing_ok=True)
            self.add("--from", entry, "--factor", "4")
            listed = re.search(r"from (\S+ \S+)", self.run_cli()[1]).group(1)
            self.assertEqual(self.run_cli("remove", "--from", listed)[0], 0, listed)

    def test_every_invalid_call_exits_1_and_leaves_the_file_byte_for_byte(self) -> None:
        self.add("--from", "2027-02-03T14:00", "--to", "2027-02-05T14:00", "--factor", "4")
        before = paths.metering_file().read_bytes()
        later = ("--from", "2027-03-01T00:00")
        for arguments in (("add", *later, "--factor", "30"), ("add", *later, "--factor", "0"),
                          ("add", *later, "--factor", "nan"), ("add", *later, "--factor", "four"), ("add", *later),
                          ("add", *later, "--to", "2027-03-01T00:00", "--factor", "2"),
                          ("add", *later, "--to", "2027-02-01T00:00", "--factor", "2"),
                          ("add", "--from", "2027-02-04T00:00", "--to", "2027-02-06T00:00", "--factor", "2"),
                          ("add", "--from", "2027-02-03T14:00", "--factor", "2"),
                          ("add", *later, "--ignore"),
                          ("add", *later, "--to", "2027-03-02T00:00", "--ignore", "--factor", "2"),
                          ("add", "--from", "tomorrow", "--factor", "2"),
                          ("add", "--from", "2027-02-30T00:00", "--factor", "2"),
                          ("add", "--from", "1999-01-01T00:00", "--factor", "2"),
                          ("add", *later, "--to", "soon", "--factor", "2"),
                          ("remove", *later), ("remove", "--from", "x")):
            for language in ("en", "de"):
                with self.subTest(arguments=arguments, language=language):
                    save_config(Config(language=language))
                    code, text = self.run_cli(*arguments)
                    self.assertEqual(code, 1, text)
                    self.assertNotIn("metering.refused", text)
                    self.assertEqual(paths.metering_file().read_bytes(), before)

    def test_a_damaged_file_stops_add_and_remove_and_the_list_says_so(self) -> None:
        paths.metering_file().write_text("{")
        for arguments in (("add", "--from", "2027-02-03T14:00", "--factor", "4"),
                          ("remove", "--from", "2027-02-03T14:00")):
            code, text = self.run_cli(*arguments)
            self.assertEqual(code, 1, text)
            self.assertIn("metering.json", text)
        self.assertEqual(paths.metering_file().read_text(), "{")
        code, text = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("metering.json", text)

    def test_the_list_says_where_each_period_comes_from_and_whether_it_counts(self) -> None:
        hour = 3600
        now = 1801659600
        write_json_atomic(paths.session_history_file(), {"detected": [
            {"start": now - 900 * hour, "end": now - 800 * hour, "factor": .6, "running": False},
            {"start": now - 700 * hour, "end": now - 600 * hour, "factor": 1.8, "running": False},
            {"start": now - 500 * hour, "end": now - 400 * hour, "factor": .6, "running": False},
            {"start": now - 100 * hour, "end": now, "factor": .6, "running": True}]})
        ownentries.add(ownentries.Entry(now - 500 * hour, now - 490 * hour, 2.0))
        ownentries.add(ownentries.Entry(now - 100 * hour, now - 90 * hour, None, True))
        with mock.patch.object(metering, "ANNOUNCED", (metering.Period(now - 2000 * hour, now - 1900 * hour, .5),)):
            text = self.run_cli()[1]
            save_config(Config(language="en", announced_periods=False, detected_periods=False))
            off = self.run_cli()[1]
        found = [line for line in text.split("Detected periods:")[1].splitlines() if line.startswith("  2")]
        for line, ending in zip(found, ("counted in the forecast", "a percent brought less, not counted",
                                        "next to your entry, not counted",
                                        "running, not counted before it ends, report switched off")):
            self.assertTrue(line.endswith(ending), line)
        self.assertEqual(len(found), 4)
        self.assertEqual(off.count("switched off in the settings"), 2)
        self.assertNotIn("counted in the forecast", off)

    def test_a_running_or_dearer_find_over_a_counted_one_is_not_called_counted(self) -> None:
        hour = 3600
        now = 1801659600
        write_json_atomic(paths.session_history_file(), {"detected": [
            {"start": now - 900 * hour, "end": now - 800 * hour, "factor": .6, "running": False},
            {"start": now - 880 * hour, "end": now - 820 * hour, "factor": 1.8, "running": False},
            {"start": now - 850 * hour, "end": now, "factor": .6, "running": True}]})
        found = [line for line in self.run_cli()[1].split("Detected periods:")[1].splitlines()
                 if line.startswith("  2")]
        for line, ending in zip(found, ("counted in the forecast", "a percent brought less, not counted",
                                        "running, not counted before it ends")):
            self.assertTrue(line.endswith(ending), line)
        self.assertEqual(len(found), 3)

    def test_it_acts_at_once(self) -> None:
        now = 1_796_071_626
        app.save_snapshot(Snapshot(now, "statusline", {"seven_day": Window("seven_day", 30, now + 3 * 86400)}), None)
        usagehours._open().close()
        start = time.strftime("%Y-%m-%dT%H:00", time.localtime(now - 7200))
        with mock.patch("time.time", return_value=now), \
                mock.patch.object(usagehours, "refresh_changes", return_value="ok") as refresh:
            app._update_budget(app.load_snapshot(), now, Config())
            self.add("--from", start, "--factor", "4")
            refresh.assert_called_once_with(now)
            written = json.loads(paths.budget_file().read_text())["windows"]["week"]["metering"]
            self.assertEqual(written["factor"], 4.0)
            self.run_cli("remove", "--from", start)
            self.assertEqual(refresh.call_count, 2)
            self.assertIsNone(json.loads(paths.budget_file().read_text())["windows"]["week"]["metering"])

    def test_with_a_busy_lock_it_is_saved_and_says_when_it_takes_effect(self) -> None:
        usagehours._open().close()
        with locking.exclusive(paths.changes_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            text = self.add("--from", "2027-02-03T14:00", "--factor", "4")
        self.assertIn("next collection", text)
        self.assertEqual(len(self.stored()), 1)
        with mock.patch.object(usagehours, "refresh_changes", side_effect=sqlite3.OperationalError("locked")):
            code, text = self.run_cli("remove", "--from", "2027-02-03T14:00")
        self.assertEqual((code, self.stored()), (0, []))
        self.assertIn("next collection", text)

    def test_without_a_history_no_database_appears(self) -> None:
        self.add("--from", "2027-02-03T14:00", "--factor", "4")
        self.assertFalse(paths.database_file().exists())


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
