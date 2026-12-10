"""Setup check: one check function per item, on artificial files (fake home, TOKENTEMPO_HOME)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import shutil
import sys
import time
from pathlib import Path
from unittest import mock

from helpers import TempHomeTestCase

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app, doctor, paths  # noqa: E402
from tokentempo import __version__  # noqa: E402
from tokentempo.config import Config  # noqa: E402
from tokentempo.i18n import Translator  # noqa: E402

FOREIGN = "fremder-inhalt-geheim"


class DoctorTestCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = Path(self._tmp.name) / "home"
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        self.now = time.time()
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.binary = paths.data_dir() / "bin" / "tokentempo"

    def tearDown(self) -> None:
        self._env.stop()
        super().tearDown()

    def make_binary(self) -> None:
        self.binary.parent.mkdir(parents=True, exist_ok=True)
        self.binary.write_text("#!/bin/sh\n")
        self.binary.chmod(0o755)

    def settings(self, data: dict) -> None:
        (self.claude / "settings.json").write_text(json.dumps(data), encoding="utf-8")

    def hook_settings(self, matcher: str = "Agent", command: "str | None" = None) -> dict:
        command = command if command is not None else f"B='{self.binary}'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"
        return {"hooks": {"PreToolUse": [{"matcher": matcher, "hooks": [{"type": "command", "command": command}]}]}}

    def context(self, config: "Config | None" = None) -> doctor.Context:
        return doctor.Context.build(home=self.home, now=self.now, config=config or Config())

    def check(self, name: str, config: "Config | None" = None) -> dict:
        return getattr(doctor, f"check_{name}")(self.context(config))


class HookTests(DoctorTestCase):
    def test_ok_with_agent_matcher_and_binary(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings())
        self.assertEqual(self.check("hook")["status"], "ok")

    def test_no_settings_file_is_an_error(self) -> None:
        self.assertEqual(self.check("hook")["status"], "error")

    def test_wildcard_hook_does_not_count(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings(matcher="*"))
        self.assertEqual(self.check("hook")["code"], "missing")

    def test_other_command_on_agent_does_not_count(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings(command="echo guard"))
        self.assertEqual(self.check("hook")["code"], "missing")

    def test_missing_binary_is_an_error(self) -> None:
        self.settings(self.hook_settings())
        result = self.check("hook")
        self.assertEqual((result["code"], result["status"]), ("no_binary", "error"))

    def test_no_hook_entry_is_a_warning(self) -> None:
        self.make_binary()
        self.settings({})
        result = self.check("hook")
        self.assertEqual((result["code"], result["status"]), ("missing", "warning"))

    def test_home_variable_in_the_command_is_expanded(self) -> None:
        os.environ["TOKENTEMPO_HOME"] = str(self.home / "daten")  # inside the fake home, as in a real install
        self.binary = paths.data_dir() / "bin" / "tokentempo"
        self.make_binary()
        for variable in ("$HOME", "${HOME}", "~"):
            self.settings(self.hook_settings(command=f'B="{variable}/daten/bin/tokentempo"; "$B" guard'))
            self.assertEqual(self.check("hook")["status"], "ok", variable)

    def test_other_binary_path_is_a_warning(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings(command="'/elsewhere/tokentempo/bin/tokentempo' guard"))
        self.assertEqual(self.check("hook")["status"], "warning")

    def test_broken_settings_json_is_an_error(self) -> None:
        (self.claude / "settings.json").write_text("{kaputt", encoding="utf-8")
        self.assertEqual(self.check("hook")["status"], "error")

    def test_claude_config_dir_is_used(self) -> None:
        other = Path(self._tmp.name) / "anderes"
        other.mkdir()
        self.make_binary()
        (other / "settings.json").write_text(json.dumps(self.hook_settings()), encoding="utf-8")
        os.environ["CLAUDE_CONFIG_DIR"] = str(other)
        self.assertEqual(self.check("hook")["status"], "ok")


class InstallRecordTests(DoctorTestCase):
    def test_without_a_record_it_is_a_warning(self) -> None:
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("warning", "missing"))

    def test_with_a_record_it_is_ok_and_names_the_origin(self) -> None:
        (paths.data_dir() / "install.json").write_text(json.dumps({"version": 1, "origin": "clone"}))
        result = self.check("install")
        self.assertEqual((result["status"], result["detail"]["origin"]), ("ok", "clone"))

    def test_a_foreign_origin_value_is_not_shown(self) -> None:
        (paths.data_dir() / "install.json").write_text(json.dumps({"origin": FOREIGN}))
        self.assertNotIn(FOREIGN, json.dumps(self.check("install")))

    def test_the_check_writes_nothing(self) -> None:
        before = sorted(p.name for p in paths.data_dir().iterdir())
        self.check("install")
        self.assertEqual(sorted(p.name for p in paths.data_dir().iterdir()), before)


class InstallOriginTests(DoctorTestCase):
    """Origin, the core the wrapper starts, a stale fallback copy and the version of the app."""

    def setUp(self) -> None:
        super().setUp()
        self.origin = Path(self._tmp.name) / "prefix/opt/tokentempo/libexec"
        self.copy = paths.data_dir() / "app"
        for base in (self.origin, self.copy):
            (base / "src/tokentempo").mkdir(parents=True)
            (base / "src/cli.py").write_text("print(1)\n")
            (base / "src/tokentempo/mod.py").write_text("X = 1\n")

    def record(self, origin: str = "homebrew") -> None:
        (paths.data_dir() / "install.json").write_text(json.dumps(
            {"version": 1, "origin": origin, "origin_path": str(self.origin)}))

    def app_plist(self, version: "str | None", raw: "bytes | None" = None) -> Path:
        plist = self.home / "Applications/TokenTempo.app/Contents/Info.plist"
        plist.parent.mkdir(parents=True)
        plist.write_bytes(raw if raw is not None else plistlib.dumps({"CFBundleShortVersionString": version}))
        return plist

    def test_homebrew_with_the_origin_present_starts_the_origin(self) -> None:
        self.record()
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("ok", "ok"))
        self.assertEqual((result["detail"]["origin"], result["detail"]["core"]), ("homebrew", "origin"))

    def test_a_clone_starts_the_copy(self) -> None:
        self.record("clone")
        self.assertEqual(self.check("install")["detail"]["core"], "copy")

    def test_a_removed_homebrew_origin_warns_and_names_the_copy_as_the_core(self) -> None:
        self.record()
        shutil.rmtree(self.origin)
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("warning", "origin_removed"))
        fix = doctor.localized(doctor.run(self.home, self.now, Config()), Translator("en"))
        text = next(c["fix"] for c in fix["checks"] if c["id"] == "install")
        self.assertIn("Application\\ Support/tokentempo/bin/tokentempo teardown", text)
        self.assertIn("setup --origin", text)

    def test_a_copy_that_differs_from_the_homebrew_origin_is_noted(self) -> None:
        self.record()
        (self.origin / "src/tokentempo/mod.py").write_text("X = 2\n")
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("warning", "copy_stale"))

    def test_a_missing_copy_counts_as_different(self) -> None:
        self.record()
        shutil.rmtree(self.copy)
        self.assertEqual(self.check("install")["code"], "copy_stale")

    def test_an_equal_copy_is_ok(self) -> None:
        self.record()
        self.assertEqual(self.check("install")["code"], "ok")

    def test_a_clone_origin_is_never_compared(self) -> None:
        self.record("clone")
        (self.origin / "src/tokentempo/mod.py").write_text("X = 2\n")
        self.assertEqual(self.check("install")["code"], "ok")

    def test_an_app_with_another_version_than_the_core_is_a_note(self) -> None:
        self.record()
        self.app_plist("0.0.1")
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("warning", "app_outdated"))
        self.assertEqual((result["detail"]["app_version"], result["detail"]["core_version"]),
                         ("0.0.1", __version__))

    def test_an_app_with_the_version_of_the_core_is_ok(self) -> None:
        self.record()
        self.app_plist(__version__)
        self.assertEqual(self.check("install")["code"], "ok")

    def test_a_missing_or_broken_info_plist_is_no_note(self) -> None:
        self.record()
        self.assertEqual(self.check("install")["code"], "ok")
        self.app_plist(None, raw=b"<plist><dict><key>x")
        self.assertEqual(self.check("install")["code"], "ok")

    def test_a_plist_without_a_version_string_or_a_list_is_no_note(self) -> None:
        self.record()
        plist = self.app_plist(None, raw=plistlib.dumps({"CFBundleName": "x"}))
        self.assertEqual(self.check("install")["code"], "ok")
        plist.write_bytes(plistlib.dumps(["a"]))
        self.assertEqual(self.check("install")["code"], "ok")

    def test_a_removed_origin_comes_before_a_stale_copy_and_an_old_app(self) -> None:
        self.record()
        shutil.rmtree(self.origin)
        self.app_plist("0.0.1")
        self.assertEqual(self.check("install")["code"], "origin_removed")

    def test_all_new_texts_exist_in_both_languages_and_the_check_writes_nothing(self) -> None:
        for lang in ("de", "en"):
            t = Translator(lang)
            for code in ("origin_removed", "copy_stale", "app_outdated"):
                for suffix in ("", ".fix"):
                    key = f"doctor.install.{code}{suffix}"
                    self.assertNotEqual(t(key, app_version="1", core_version="2"), key, (lang, key))
        self.record()
        before = sorted(str(p) for p in paths.data_dir().rglob("*"))
        self.check("install")
        self.assertEqual(sorted(str(p) for p in paths.data_dir().rglob("*")), before)


class PermissionTests(DoctorTestCase):
    def allow(self, *entries: str) -> None:
        self.settings({"permissions": {"allow": list(entries)}})

    def test_entry_for_budget_json_is_ok(self) -> None:
        self.allow('Bash("$HOME/Library/Application Support/tokentempo/bin/tokentempo" budget --json)')
        self.assertEqual(self.check("permission")["status"], "ok")

    def test_full_path_entry_is_ok(self) -> None:
        self.allow(f'Bash("{self.binary}" budget --json)')
        self.assertEqual(self.check("permission")["status"], "ok")

    def test_missing_entry_is_a_warning(self) -> None:
        self.allow("Bash(ls)", 'Bash("/x/tokentempo/bin/tokentempo" costs)')
        self.assertEqual(self.check("permission")["status"], "warning")

    def test_no_settings_is_a_warning(self) -> None:
        self.assertEqual(self.check("permission")["status"], "warning")


class McpTests(DoctorTestCase):
    def claude_json(self, data: dict) -> None:
        (self.home / ".claude.json").write_text(json.dumps(data), encoding="utf-8")

    def test_user_scope(self) -> None:
        self.claude_json({"mcpServers": {"tokentempo": {"command": "x"}, "anders": {}}})
        result = self.check("mcp")
        self.assertEqual((result["status"], result["detail"]["scope"]), ("ok", "user"))

    def test_project_scope(self) -> None:
        self.claude_json({"projects": {"/a": {"mcpServers": {}}, "/b": {"mcpServers": {"tokentempo": {}}}}})
        result = self.check("mcp")
        self.assertEqual((result["status"], result["detail"]["scope"]), ("ok", "project"))

    def test_missing_is_a_warning(self) -> None:
        self.claude_json({"mcpServers": {"anders": {}}, "projects": {"/a": "kein dict"}})
        self.assertEqual(self.check("mcp")["status"], "warning")

    def test_no_file_and_broken_file_are_warnings(self) -> None:
        self.assertEqual(self.check("mcp")["status"], "warning")
        (self.home / ".claude.json").write_text("{kaputt", encoding="utf-8")
        self.assertEqual(self.check("mcp")["status"], "warning")

    def test_nothing_foreign_reaches_the_result(self) -> None:
        self.claude_json({"mcpServers": {"tokentempo": {"command": "x", "env": {"KEY": FOREIGN}}},
                          "projects": {FOREIGN: {"history": [FOREIGN]}}, "oauthAccount": FOREIGN})
        self.assertNotIn(FOREIGN, json.dumps(doctor.run(home=self.home, now=self.now, config=Config())))


class GuardAndBudgetTests(DoctorTestCase):
    def test_guard_switch(self) -> None:
        self.assertEqual(self.check("guard")["status"], "ok")
        self.assertEqual(self.check("guard", Config(agent_guard_enabled=False))["status"], "warning")

    def write_budget(self, age_minutes: float, status: str = "ok") -> None:
        data = {"version": 2, "status": status, "observed_at": self.now - age_minutes * 60}
        paths.budget_file().write_text(json.dumps(data), encoding="utf-8")

    def test_budget_fresh_stale_missing(self) -> None:
        self.assertEqual(self.check("budget")["status"], "warning")
        self.write_budget(5)
        self.assertEqual(self.check("budget")["status"], "ok")
        self.write_budget(31)
        self.assertEqual(self.check("budget")["status"], "warning")
        self.write_budget(31)
        self.assertEqual(self.check("budget", Config(stale_after_minutes=60))["status"], "ok")


class StatuslineSkillTests(DoctorTestCase):
    def test_statusline_ours_chain_and_foreign(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": f"'{self.binary}' statusline"}})
        self.assertEqual(self.check("statusline")["status"], "ok")
        self.settings({"statusLine": {"type": "command", "command": "~/bin/other.sh"}})
        self.assertEqual(self.check("statusline")["status"], "warning")
        self.settings({})
        self.assertEqual(self.check("statusline")["status"], "warning")

    def test_skill_link(self) -> None:
        self.assertEqual(self.check("skill")["status"], "warning")
        target = Path(self._tmp.name) / "skill"
        target.mkdir()
        (self.claude / "skills").mkdir()
        link = self.claude / "skills" / "tokentempo"
        link.symlink_to(target)
        self.assertEqual(self.check("skill")["status"], "ok")
        link.unlink()
        link.symlink_to(Path(self._tmp.name) / "weg")
        self.assertEqual(self.check("skill")["status"], "warning")


class LogTests(DoctorTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.make_binary()
        self.settings(self.hook_settings())
        self.settings_time = self.now - 3600
        os.utime(self.claude / "settings.json", (self.settings_time, self.settings_time))

    def log(self, *stamps: float) -> None:
        paths.guard_log_file().write_text("".join(json.dumps({"ts": ts}) + "\n" for ts in stamps), encoding="utf-8")

    def test_no_entry_with_hook_warns_about_restart(self) -> None:
        result = self.check("log")
        self.assertEqual((result["status"], result["code"]), ("warning", "restart"))

    def test_entry_older_than_settings_warns(self) -> None:
        self.log(self.settings_time - 60)
        self.assertEqual(self.check("log")["code"], "restart")

    def test_entry_after_settings_is_ok(self) -> None:
        self.log(self.settings_time - 60, self.settings_time + 60)
        result = self.check("log")
        self.assertEqual((result["status"], result["code"]), ("ok", "ok"))

    def test_no_entry_without_hook_is_ok(self) -> None:
        (self.claude / "settings.json").unlink()
        result = self.check("log")
        self.assertEqual((result["status"], result["code"]), ("ok", "none"))

    def test_guard_off_gives_no_restart_warning(self) -> None:
        self.assertEqual(self.check("log", Config(agent_guard_enabled=False))["status"], "ok")


class ReportTests(DoctorTestCase):
    def test_exit_codes_and_json(self) -> None:
        code, text = app.doctor(as_json=True, home=self.home, now=self.now)
        data = json.loads(text)
        self.assertEqual(code, 1)
        self.assertEqual(data["status"], "error")
        self.assertEqual([c["id"] for c in data["checks"]], list(doctor.CHECKS))
        self.assertTrue(all({"id", "status", "message"} <= set(c) for c in data["checks"]))

    def test_warning_only_exits_zero(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings())
        code, _ = app.doctor(as_json=True, home=self.home, now=self.now)
        self.assertEqual(code, 0)

    def test_missing_hook_exits_zero_but_hook_without_program_exits_one(self) -> None:
        self.make_binary()
        self.settings({})
        self.assertEqual(app.doctor(as_json=True, home=self.home, now=self.now)[0], 0)
        self.binary.unlink()
        self.settings(self.hook_settings())
        self.assertEqual(app.doctor(as_json=True, home=self.home, now=self.now)[0], 1)
        (self.claude / "settings.json").unlink()
        self.assertEqual(app.doctor(as_json=True, home=self.home, now=self.now)[0], 1)

    def test_guard_off_is_a_warning_not_an_error(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings())
        paths.config_file().write_text(json.dumps({"agent_guard_enabled": False}), encoding="utf-8")
        data = json.loads(app.doctor(as_json=True, home=self.home, now=self.now)[1])
        self.assertEqual({c["id"]: c["status"] for c in data["checks"]}["guard"], "warning")
        self.assertEqual(data["status"], "warning")

    def test_table_in_both_languages_with_fix_lines(self) -> None:
        for language, word in (("de", "Fehler"), ("en", "error")):
            paths.config_file().write_text(json.dumps({"language": language}), encoding="utf-8")
            _, text = app.doctor(home=self.home, now=self.now)
            self.assertIn(word, text)
            self.assertGreater(len(text.splitlines()), len(doctor.CHECKS))
            self.assertNotIn("doctor.", text)  # no raw translation key

    def assert_unreadable(self, data: dict, check_id: str) -> None:
        item = {c["id"]: c for c in data["checks"]}[check_id]
        self.assertEqual((item["status"], item["code"]), ("error", "unreadable"))
        self.assertTrue(item["message"] and item["fix"])
        self.assertEqual(data["status"], "error")

    def test_unreadable_claude_dir_is_an_error_not_a_traceback(self) -> None:
        self.claude.chmod(0)
        try:
            self.assertEqual(app.doctor(home=self.home, now=self.now)[0], 1)
            data = json.loads(app.doctor(as_json=True, home=self.home, now=self.now)[1])
        finally:
            self.claude.chmod(0o755)
        self.assert_unreadable(data, "skill")

    def test_huge_timestamp_in_guard_log_is_an_error_not_a_traceback(self) -> None:
        paths.guard_log_file().parent.mkdir(parents=True, exist_ok=True)
        paths.guard_log_file().write_text(json.dumps({"ts": 1e300}) + "\n", encoding="utf-8")
        data = json.loads(app.doctor(as_json=True, home=self.home, now=self.now)[1])
        self.assert_unreadable(data, "log")
        self.assertNotIn("e+300", json.dumps(data))  # the number itself; temp paths can hold "1e"
        paths.config_file().write_text(json.dumps({"language": "de"}), encoding="utf-8")
        self.assertIn("Nicht lesbar", app.doctor(home=self.home, now=self.now)[1])

    def test_a_failing_check_does_not_stop_the_others(self) -> None:
        for error in (OSError, ValueError, OverflowError, RecursionError):
            with self.subTest(error=error.__name__), mock.patch.dict(
                    doctor._CHECK_FUNCTIONS, {"mcp": mock.Mock(side_effect=error("secret-content"))}):
                data = json.loads(app.doctor(as_json=True, home=self.home, now=self.now)[1])
                self.assertEqual([c["id"] for c in data["checks"]], list(doctor.CHECKS))
                self.assert_unreadable(data, "mcp")
                self.assertNotIn("secret-content", json.dumps(data))

    def test_every_message_key_exists_in_both_languages(self) -> None:
        from tokentempo.i18n import STRINGS
        for key in doctor.message_keys():
            for language in STRINGS:
                self.assertIn(key, STRINGS[language], key)

    def test_cli_command(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            code = cli.main(["doctor", "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "error")


if __name__ == "__main__":
    import unittest
    unittest.main()
