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

from helpers import DAMAGE_KINDS, TempHomeTestCase, damage_history, locked_history, remember_claude_dir

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import app, doctor, historycopy, paths, store  # noqa: E402
from tokentempo import __version__  # noqa: E402
from tokentempo.config import Config, load_config  # noqa: E402
from tokentempo.i18n import Translator  # noqa: E402
from tokentempo.sessionlogs import HISTORY_WEEKS  # noqa: E402
from tokentempo.store import Store  # noqa: E402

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

    def plain_wrapper(self) -> None:
        from tokentempo import installer
        wrapper = installer.layout(self.home).wrapper
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        wrapper.write_text("#!/bin/sh\n")
        wrapper.chmod(0o755)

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

    def test_path_with_a_single_quote_is_recognised(self) -> None:
        os.environ["TOKENTEMPO_HOME"] = str(self.home / "it's data")
        self.binary = paths.data_dir() / "bin" / "tokentempo"
        self.make_binary()
        quoted = "'" + str(self.binary).replace("'", "'\\''") + "'"
        self.settings(self.hook_settings(command=f'B={quoted}; [ -x "$B" ] || exit 0; "$B" guard || exit 0'))
        self.assertEqual(self.check("hook")["status"], "ok")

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
        self.plain_wrapper()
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
        self.plain_wrapper()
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


class InstallPythonTests(DoctorTestCase):
    """Which Python the wrapper takes, and what happens when the remembered one is gone."""

    def setUp(self) -> None:
        super().setUp()
        self.bin = Path(self._tmp.name) / "pybin"
        self.bin.mkdir()

    def python(self, name: str, present: bool = True) -> str:
        path = self.bin / name
        if present:
            path.write_text("#!/bin/sh\n")
            path.chmod(0o755)
        return str(path)

    def record(self, **extra: object) -> None:
        (paths.data_dir() / "install.json").write_text(json.dumps({"version": 1, "origin": "clone", **extra}))

    def wrapper(self, *pythons: str) -> None:
        from tokentempo import installer
        lay = installer.layout(self.home)
        lay.wrapper.parent.mkdir(parents=True, exist_ok=True)
        lay.wrapper.write_text(installer.wrapper_text(lay, pythons))
        os.chmod(lay.wrapper, 0o755)

    def test_the_remembered_python_is_there_and_named(self) -> None:
        first = self.python("python3")
        self.record(python=first)
        self.wrapper(first, self.python("other"))
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("ok", "ok"))
        self.assertEqual(result["detail"]["python"], first)
        text = next(c["message"] for c in doctor.localized(doctor.run(self.home, self.now, Config()),
                                                           Translator("en"))["checks"] if c["id"] == "install")
        self.assertIn(first, text)

    def test_a_missing_remembered_python_warns_and_names_the_replacement(self) -> None:
        gone = self.python("gone", present=False)
        second = self.python("second")
        self.record(python=gone)
        self.wrapper(gone, second)
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("warning", "python_missing"))
        self.assertEqual((result["detail"]["python"], result["detail"]["remembered"]), (second, gone))

    def test_a_python_that_is_not_executable_counts_as_missing(self) -> None:
        not_executable = self.python("not-executable")
        os.chmod(not_executable, 0o644)
        second = self.python("second")
        self.record(python=not_executable)
        self.wrapper(not_executable, second)
        self.assertEqual(self.check("install")["code"], "python_missing")

    def test_no_executable_candidate_is_an_error(self) -> None:
        gone = self.python("gone", present=False)
        self.record(python=gone)
        self.wrapper(gone, self.python("gone2", present=False))
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("error", "no_python"))

    def test_no_python_comes_before_the_notes_about_the_origin(self) -> None:
        gone = self.python("gone", present=False)
        self.record(python=gone, origin="homebrew", origin_path=str(Path(self._tmp.name) / "nowhere"))
        self.wrapper(gone)
        self.assertEqual(self.check("install")["code"], "no_python")

    def test_a_missing_python_comes_after_a_removed_origin(self) -> None:
        gone = self.python("gone", present=False)
        self.record(python=gone, origin="homebrew", origin_path=str(Path(self._tmp.name) / "nowhere"))
        self.wrapper(gone, self.python("second"))
        self.assertEqual(self.check("install")["code"], "origin_removed")

    def test_paths_with_quotes_and_dollar_signs_are_read_back(self) -> None:
        odd = self.python('we"ird $x`y')
        self.record(python=odd)
        self.wrapper(odd)
        result = self.check("install")
        self.assertEqual((result["code"], result["detail"]["python"]), ("ok", odd))

    def test_a_missing_or_not_executable_wrapper_is_a_warning_with_its_path(self) -> None:
        from tokentempo import installer
        lay = installer.layout(self.home)
        self.record()
        result = self.check("install")
        self.assertEqual((result["status"], result["code"]), ("warning", "wrapper_missing"))
        self.assertEqual(result["detail"]["wrapper"], str(lay.wrapper))
        lay.wrapper.parent.mkdir(parents=True, exist_ok=True)
        lay.wrapper.write_text("#!/bin/sh\n")
        os.chmod(lay.wrapper, 0o644)
        self.assertEqual(self.check("install")["code"], "wrapper_missing")
        os.chmod(lay.wrapper, 0o755)
        self.assertEqual(self.check("install")["code"], "ok")

    def test_without_an_install_record_a_missing_wrapper_stays_missing(self) -> None:
        self.assertEqual(self.check("install")["code"], "missing")

    def test_a_missing_wrapper_comes_before_no_python(self) -> None:
        self.record(python=self.python("gone", present=False), origin="homebrew",
                    origin_path=str(Path(self._tmp.name) / "nowhere"))
        self.assertEqual(self.check("install")["code"], "wrapper_missing")

    def test_without_a_loop_line_nothing_is_said_about_python(self) -> None:
        self.record(python=self.python("gone", present=False))
        from tokentempo import installer
        lay = installer.layout(self.home)
        lay.wrapper.parent.mkdir(parents=True, exist_ok=True)
        lay.wrapper.write_text("#!/bin/sh\nexec python3 /x/cli.py \"$@\"\n")  # before 0.2.0
        os.chmod(lay.wrapper, 0o755)
        result = self.check("install")
        self.assertEqual((result["code"], result["detail"]["python"]), ("ok", ""))
        lay.wrapper.write_bytes(b"\xff\xfe\x00for PY in")  # not text
        self.assertEqual(self.check("install")["code"], "ok")

    def test_a_record_without_python_still_names_the_wrapper_choice(self) -> None:
        first = self.python("python3")
        self.record()
        self.wrapper(first)
        result = self.check("install")
        self.assertEqual((result["code"], result["detail"]["python"]), ("ok", first))
        (paths.data_dir() / "install.json").write_text(json.dumps({"version": 1, "origin": "clone", "python": 5}))
        self.assertEqual(self.check("install")["code"], "ok")

    def test_texts_exist_in_both_languages_and_the_check_writes_nothing(self) -> None:
        for lang in ("de", "en"):
            t = Translator(lang)
            for key in ("doctor.install.ok.python", "doctor.install.python_missing", "doctor.install.python_missing.fix",
                        "doctor.install.no_python", "doctor.install.no_python.fix",
                        "doctor.install.wrapper_missing", "doctor.install.wrapper_missing.fix"):
                self.assertNotEqual(t(key, origin="o", core="c", python="p", remembered="r", wrapper="w"), key, (lang, key))
        first = self.python("python3")
        self.record(python=first)
        self.wrapper(first)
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

    def test_the_file_in_the_default_folder_counts_first_only_next_to_the_variable(self) -> None:
        self.claude_json({"projects": {"/a": {"mcpServers": {"tokentempo": {}}}}})
        (self.claude / ".claude.json").write_text(json.dumps({"mcpServers": {"tokentempo": {}}}), encoding="utf-8")
        self.assertEqual(self.check("mcp")["detail"]["scope"], "project")
        for value in (str(self.claude), f"{self.claude}/"):
            with self.subTest(value=value):
                os.environ["CLAUDE_CONFIG_DIR"] = value
                self.assertEqual(self.check("mcp")["detail"]["scope"], "user")

    def test_the_variable_alone_for_the_default_folder_leaves_the_file_in_the_home(self) -> None:
        self.claude_json({"mcpServers": {"tokentempo": {}}})
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.claude)
        self.assertEqual(self.check("mcp")["status"], "ok")

    def test_an_entry_only_in_the_file_the_sessions_do_not_read_is_missing(self) -> None:
        (self.claude / ".claude.json").write_text("{}", encoding="utf-8")
        other = self.home / "other"
        for entry in ({"mcpServers": {"tokentempo": {}}}, {"projects": {"/a": {"mcpServers": {"tokentempo": {}}}}}):
            self.claude_json(entry)
            for folder in (self.claude, other):
                with self.subTest(entry=list(entry), folder=folder.name):
                    os.environ["CLAUDE_CONFIG_DIR"] = str(folder)
                    self.assertEqual(self.check("mcp")["status"], "warning")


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

    def statusline(self, command: str) -> str:
        self.settings({"statusLine": {"type": "command", "command": command}})
        return self.check("statusline")["code"]

    def test_a_foreign_statusline_that_names_tokentempo_is_missing(self) -> None:
        for command in ("~/bin/tokentempo-fancy.sh", "/opt/tokentempo/bin/other statusline",
                        "echo tokentempo", f"'/elsewhere/{self.binary.name}x' statusline",
                        f"{self.binary}"):  # the wrapper without ``statusline``
            self.assertEqual(self.statusline(command), "missing", command)

    def test_the_own_statusline_is_ok_at_all_three_levels(self) -> None:
        self.assertEqual(self.statusline(f"'{self.binary}' statusline"), "ok")  # 1: the wrapper of this data folder
        self.assertEqual(self.statusline(f'"{self.binary}" statusline'), "ok")
        home = str(self.home)
        relative = str(self.binary).replace(home, "$HOME", 1)
        if relative != str(self.binary):
            self.assertEqual(self.statusline(f'"{relative}" statusline'), "ok")
        os.environ["TOKENTEMPO_HOME"] = str(self.home / "daten")
        binary = paths.data_dir() / "bin" / "tokentempo"
        for variable in ("$HOME", "${HOME}", "~"):
            self.assertEqual(self.statusline(f'"{variable}/daten/bin/tokentempo" statusline'), "ok", variable)
        exact = "FOO=1 /weird/launcher --x"  # 2: exactly what setup wrote, whatever it looks like
        self.assertEqual(self.statusline(exact), "missing")
        (paths.data_dir() / "install.json").write_text(json.dumps({"wrote": {"statusline": exact}}))
        self.assertEqual(self.statusline(exact), "ok")
        self.assertEqual(self.statusline(exact + " "), "missing")
        # 3: the wrapper of another place (home moved)
        self.assertEqual(self.statusline("'/old/home/x/tokentempo/bin/tokentempo' statusline"), "ok")
        self.assertTrue(binary.name)

    def test_the_statusline_check_works_without_and_with_a_broken_install_json(self) -> None:
        self.assertEqual(self.statusline(f"'{self.binary}' statusline"), "ok")
        (paths.data_dir() / "install.json").write_text("{kaputt")
        self.assertEqual(self.statusline(f"'{self.binary}' statusline"), "ok")
        self.assertEqual(self.statusline("echo tokentempo"), "missing")
        (paths.data_dir() / "install.json").write_text(json.dumps({"wrote": "x"}))
        self.assertEqual(self.statusline("echo tokentempo"), "missing")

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


class RetentionTests(DoctorTestCase):
    """``cleanupPeriodDays`` against the weeks the cold start reads."""

    def code(self, value: object = "absent") -> str:
        self.settings({} if value == "absent" else {"cleanupPeriodDays": value})
        return self.check("retention")["code"]

    def test_missing_value_is_a_warning(self) -> None:
        result = self.check("retention")  # no settings.json at all
        self.assertEqual((result["status"], result["code"]), ("warning", "missing"))
        self.assertEqual(self.code(), "missing")

    def test_below_the_limit_is_a_warning_with_value_and_weeks(self) -> None:
        self.assertEqual(self.code(30), "short")
        detail = self.check("retention")["detail"]
        self.assertEqual((detail["days"], detail["weeks"]), (30, 4))
        self.assertEqual(self.code(83), "short")

    def test_exactly_the_history_is_ok(self) -> None:
        self.assertEqual(self.code(HISTORY_WEEKS * 7), "ok")
        self.assertEqual(self.check("retention")["status"], "ok")

    def test_above_the_limit_is_ok(self) -> None:
        self.assertEqual(self.code(90), "ok")
        self.assertEqual(self.code(100000), "ok")

    def test_no_valid_number_counts_as_missing(self) -> None:
        for value in ("90", True, False, -5, None, [90], 90.5, {"a": 1}):
            self.assertEqual(self.code(value), "missing", repr(value))

    def test_broken_settings_json_counts_as_missing(self) -> None:
        (self.claude / "settings.json").write_text("{kaputt", encoding="utf-8")
        self.assertEqual(self.check("retention")["code"], "missing")

    def test_texts_in_both_languages_with_the_fix(self) -> None:
        self.assertIn("retention", doctor.CHECKS)
        for language, finding, fix in (("de", "30 Tage", "gelöschte"), ("en", "30 days", "deleted")):
            t = Translator(language)
            for code, value in (("missing", "absent"), ("short", 30)):
                self.code(value)
                item = next(c for c in doctor.localized(doctor.run(self.home, self.now), t)["checks"]
                            if c["id"] == "retention")
                self.assertEqual(item["code"], code)
                self.assertIn(finding, item["message"])
                self.assertIn(f'"cleanupPeriodDays": {doctor.HISTORY_WEEKS * 7}', item["fix"])
                self.assertIn(fix, item["fix"])
                self.assertNotIn("doctor.", item["message"] + item["fix"])
        self.settings({"cleanupPeriodDays": 90})
        ok = next(c for c in doctor.localized(doctor.run(self.home, self.now), Translator("en"))["checks"]
                  if c["id"] == "retention")
        self.assertNotIn("fix", ok)

    def test_the_check_is_part_of_the_run(self) -> None:
        self.assertIn("retention", [c["id"] for c in doctor.run(self.home, self.now)["checks"]])


class HistoryTests(DoctorTestCase):
    def test_a_failed_collection_is_a_warning_with_exit_code_0(self) -> None:
        paths.collector_state_file().write_text(json.dumps({"bootstrap_error": "broken\u202e"}))
        result = self.check("history")
        self.assertEqual((result["status"], result["code"]), ("warning", "failed"))
        self.make_binary()
        self.settings(self.hook_settings())
        for language in ("de", "en"):
            paths.config_file().write_text(json.dumps({"language": language}))
            code, text = app.doctor(home=self.home, now=self.now)
            self.assertEqual(code, 0)
            self.assertIn("collector.log", text)
            self.assertNotIn("broken", text)

    def series(self, content: object) -> None:
        paths.session_history_file().write_text(json.dumps(content))

    def test_a_missing_and_an_old_series_are_warnings(self) -> None:
        def code() -> str:
            return self.check("history")["code"]

        self.assertEqual((code(), self.check("history")["status"]), ("missing", "warning"))
        self.series({"generated_at": self.now - 86400, "values": []})
        self.assertEqual(code(), "ok")
        self.series({"generated_at": self.now - 86401, "values": []})
        self.assertEqual((code(), self.check("history")["status"]), ("stale", "warning"))
        for broken in ({}, {"generated_at": "now"}, {"generated_at": True}):
            self.series(broken)
            self.assertEqual(code(), "stale", broken)
        paths.collector_state_file().write_text(json.dumps({"bootstrap_error": "broken"}))
        self.assertEqual(code(), "failed")

    def test_missing_and_stale_say_what_to_do(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings())
        for language in ("de", "en"):
            paths.config_file().write_text(json.dumps({"language": language}))
            for content in (None, {"generated_at": 0}):
                if content is not None:
                    self.series(content)
                code, text = app.doctor(home=self.home, now=self.now)
                self.assertEqual(code, 0)
                self.assertIn("tokentempo bootstrap", text)
                self.assertNotIn("doctor.history", text)
            paths.session_history_file().unlink()

    def test_a_damaged_history_is_a_warning_that_goes_before_the_others(self) -> None:
        paths.collector_state_file().write_text(json.dumps({"bootstrap_error": "broken"}))
        for kind in DAMAGE_KINDS:
            with self.subTest(kind):
                damage_history(paths.database_file(), kind)
                result = self.check("history")
                self.assertEqual((result["status"], result["code"]), ("warning", "damaged"))
        self.make_binary()
        self.settings(self.hook_settings())
        for language in ("de", "en"):
            paths.config_file().write_text(json.dumps({"language": language}))
            code, text = app.doctor(home=self.home, now=self.now)
            self.assertEqual(code, 0)
            self.assertIn("history.sqlite3", text)
            self.assertNotIn("doctor.history", text)

    def test_a_locked_history_is_not_damaged(self) -> None:
        self.series({"generated_at": self.now})
        Store(paths.database_file()).connect().close()
        with locked_history(paths.database_file()), mock.patch.object(store, "READ_WAIT_SECONDS", 0.05):
            self.assertEqual(self.check("history")["code"], "ok")

    def collected(self) -> None:
        with contextlib.closing(Store(paths.database_file()).connect()) as conn, conn:
            conn.execute("CREATE TABLE harvest (last_success INTEGER)")
            conn.execute("INSERT INTO harvest VALUES (1)")

    def test_a_missing_and_an_old_copy_are_warnings(self) -> None:
        self.collected()
        self.series({"generated_at": self.now})
        self.assertEqual(self.check("history")["code"], "no_copy")
        historycopy.write_copy()
        self.assertEqual(self.check("history")["code"], "ok")
        os.utime(paths.history_copy_file(), (self.now - 86401, self.now - 86401))
        self.assertEqual((self.check("history")["code"], self.check("history")["status"]), ("no_copy", "warning"))

    def test_a_restored_history_is_told_for_seven_days(self) -> None:
        self.collected()
        self.series({"generated_at": self.now})
        for from_copy, code in ((True, "restored"), (False, "restarted")):
            paths.collector_state_file().write_text(json.dumps(
                {"history_restored": {"at": self.now - 7 * 86400 + 60, "from_copy": from_copy}}))
            self.assertEqual((self.check("history")["code"], self.check("history")["status"]), (code, "warning"))
        for broken in ({"at": self.now - 7 * 86400 - 60, "from_copy": True}, {"at": "x"}, 5):
            paths.collector_state_file().write_text(json.dumps({"history_restored": broken}))
            self.assertEqual(self.check("history")["code"], "no_copy", broken)

    def test_the_order_of_the_history_findings(self) -> None:
        self.collected()
        paths.collector_state_file().write_text(json.dumps({"history_restored": {"at": self.now, "from_copy": False}}))
        self.assertEqual(self.check("history")["code"], "missing")
        self.series({"generated_at": 0})
        self.assertEqual(self.check("history")["code"], "stale")

    def test_the_new_findings_have_texts(self) -> None:
        self.make_binary()
        self.settings(self.hook_settings())
        self.collected()
        self.series({"generated_at": self.now})
        for note in (None, {"at": self.now, "from_copy": True}, {"at": self.now, "from_copy": False}):
            paths.collector_state_file().write_text(json.dumps({"history_restored": note}))
            for language in ("de", "en"):
                paths.config_file().write_text(json.dumps({"language": language}))
                text = app.doctor(home=self.home, now=self.now)[1]
                self.assertNotIn("doctor.history", text)
                self.assertNotIn("{", text.split("history-damaged")[0][-80:])
                self.assertNotIn("history-damaged", text)
                if note:
                    paths.history_damaged_file().write_bytes(b"x")
                    named = app.doctor(home=self.home, now=self.now)[1]
                    paths.history_damaged_file().unlink()
                    self.assertIn("history-damaged.sqlite3", named)
                    self.assertEqual(".recover" in named, not note["from_copy"])

    def test_without_an_error_it_is_ok(self) -> None:
        self.series({"generated_at": self.now})
        for content in (None, {}, {"last_run": 1}, ["x"]):
            if content is not None:
                paths.collector_state_file().write_text(json.dumps(content))
            self.assertEqual(self.check("history")["code"], "ok", content)
        self.assertIn("history", [c["id"] for c in doctor.run(self.home, self.now)["checks"]])


class MeteringFileTests(DoctorTestCase):
    def test_a_damaged_file_of_own_entries_is_a_warning(self) -> None:
        self.assertEqual(self.check("metering")["code"], "ok")
        paths.metering_file().write_text('{"version": 1, "periods": []}')
        self.assertEqual(self.check("metering")["code"], "ok")
        paths.metering_file().write_text("{")
        result = self.check("metering")
        self.assertEqual((result["status"], result["code"]), ("warning", "invalid"))
        self.make_binary()
        self.settings(self.hook_settings())
        for language in ("de", "en"):
            paths.config_file().write_text(json.dumps({"language": language}))
            code, text = app.doctor(home=self.home, now=self.now)
            self.assertEqual(code, 0)
            self.assertIn("metering.json", text)
            self.assertNotIn("doctor.metering", text)


class ConfigFileTests(DoctorTestCase):
    SECRET_VALUE = "curl -H token-geheim"

    def write(self, content: object) -> None:
        text = content if isinstance(content, str) else json.dumps(content)
        paths.config_file().write_text(text, encoding="utf-8")

    def outcome(self) -> tuple:
        result = self.check("config")
        return result["status"], result["code"]

    def texts(self, language: str) -> str:
        data = doctor.run(self.home, self.now)
        only = {**data, "checks": [c for c in data["checks"] if c["id"] == "config"]}
        item = doctor.localized(only, Translator(language))["checks"][0]
        return item["message"] + "\n" + item.get("fix", "")

    def test_no_file_and_a_good_file_are_ok(self) -> None:
        self.assertEqual(self.outcome(), ("ok", "ok"))
        self.write({"language": "de", "agent_min_confidence": "0.7"})
        self.assertEqual(self.outcome(), ("ok", "ok"))

    def test_abolished_and_unrelated_keys_are_not_reported(self) -> None:
        self.write({"app_costs": True, "usage_probe": True, "probe_min_minutes": 5, "newer_setting": 1})
        self.assertEqual(self.outcome(), ("ok", "ok"))

    def test_a_json_error_names_line_and_column(self) -> None:
        self.write('{\n  "chain_statusline_command": "%s",,\n}' % self.SECRET_VALUE)
        self.assertEqual(self.outcome(), ("warning", "damaged"))
        self.assertIn("Zeile 2, Spalte", self.texts("de"))
        self.assertIn("line 2, column", self.texts("en"))

    def test_empty_and_no_object(self) -> None:
        for content in ("", " \n", "[]", '"%s"' % self.SECRET_VALUE):
            with self.subTest(content):
                self.write(content)
                self.assertEqual(self.outcome(), ("warning", "no_object"))

    def test_no_rights_and_no_utf8_end_the_general_way(self) -> None:
        paths.config_file().write_bytes(b"\xff")
        checks = {c["id"]: c["code"] for c in doctor.run(self.home, self.now)["checks"]}
        self.assertEqual(checks["config"], "unreadable")
        paths.config_file().write_text("{}")
        paths.config_file().chmod(0)
        checks = {c["id"]: c["code"] for c in doctor.run(self.home, self.now)["checks"]}
        self.assertEqual(checks["config"], "unreadable")

    def test_every_value_load_config_drops_is_named(self) -> None:
        for name, value in (("agent_guard_enabled", "false"), ("agent_min_confidence", 5),
                            ("stale_after_minutes", 0), ("shared_caches", [1]), ("bar_mode", "quiet"),
                            ("language", "fr"), ("chain_statusline_command", 7), ("collect_names", None)):
            with self.subTest(name):
                self.write({name: value})
                self.assertEqual(self.outcome(), ("warning", "invalid"))
                self.assertIn(name, self.texts("en"))
                self.assertEqual(getattr(load_config(), name),
                                 False if name == "collect_names" else getattr(Config(), name))

    def test_one_and_several_values_and_the_names_note(self) -> None:
        self.write({"language": self.SECRET_VALUE})
        self.assertIn("der Wert von language", self.texts("de"))
        self.assertNotIn("collect_names", self.texts("de"))
        self.write({"language": "fr", "collect_names": "off"})
        self.assertIn("die Werte von language, collect_names", self.texts("de"))
        self.assertIn("collect_names zählt als aus", self.texts("de"))
        self.assertIn("the values of language, collect_names", self.texts("en"))
        self.assertIn("collect_names counts as off", self.texts("en"))

    def test_a_typo_names_the_meant_setting(self) -> None:
        self.write({"agent_guard_enable": False})
        self.assertEqual(self.outcome(), ("warning", "typo"))
        for language in ("de", "en"):
            text = self.texts(language)
            self.assertIn("agent_guard_enable", text)
            self.assertIn("agent_guard_enabled", text)
        self.write({"agent_guard_enable": False, "statusline_warnin": True})
        self.assertIn("statusline_warnin", self.texts("en"))

    def test_invalid_comes_before_typo(self) -> None:
        self.write({"agent_guard_enable": False, "language": "fr"})
        self.assertEqual(self.outcome(), ("warning", "invalid"))

    def test_key_names_are_cleaned_and_shortened(self) -> None:
        self.write('{"language\\u202e": 1, "language\\udcff": 2}')
        text = self.texts("en")
        self.assertNotIn("\u202e", text)
        text.encode("utf-8")
        long_name = "chain_statusline_command" + "x" * 3
        self.write({long_name: 1})
        self.assertIn(long_name, self.texts("en"))

    def test_many_keys_are_shortened(self) -> None:
        self.write({name + "x": 1 for name in ("language", "bar_mode", "api_fallback", "shared_caches",
                                               "collect_names")})
        self.assertIn("2 more", self.texts("en"))
        self.assertIn("2 weitere", self.texts("de"))

    def test_no_value_reaches_any_output(self) -> None:
        for content in ({"chain_statusline_command": [self.SECRET_VALUE], "language": self.SECRET_VALUE},
                        {"chain_statusline_comand": self.SECRET_VALUE},
                        '{"chain_statusline_command": "%s",,}' % self.SECRET_VALUE):
            self.write(content)
            for as_json in (False, True):
                self.assertNotIn("geheim", app.doctor(as_json=as_json, home=self.home, now=self.now)[1])
            self.assertNotIn("geheim", json.dumps(self.check("config")))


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


class ConfigDirTests(DoctorTestCase):
    def code(self) -> str:
        return self.check("config_dir")["code"]

    def test_nothing_remembered_and_no_variable_is_ok(self) -> None:
        self.assertEqual(self.code(), "ok")

    def test_a_variable_that_is_not_remembered_is_a_warning(self) -> None:
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.claude)
        result = self.check("config_dir")
        self.assertEqual((result["status"], result["code"]), ("warning", "unrecorded"))

    def test_the_variable_against_the_remembered_folder(self) -> None:
        link = self.home / "link"
        link.symlink_to(self.claude)
        remember_claude_dir(self.claude)
        self.assertEqual(self.code(), "ok")
        for same in (self.claude, link):
            os.environ["CLAUDE_CONFIG_DIR"] = str(same)
            self.assertEqual(self.code(), "ok", same)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / "other")
        result = self.check("config_dir")
        self.assertEqual((result["status"], result["code"]), ("warning", "differs"))

    def test_an_unreachable_folder_is_a_warning_in_both_languages(self) -> None:
        remember_claude_dir(self.home / "gone\u202e")
        result = self.check("config_dir")
        self.assertEqual((result["status"], result["code"]), ("warning", "unreachable"))
        for language in ("de", "en"):
            paths.config_file().write_text(json.dumps({"language": language}))
            _, text = app.doctor(home=self.home, now=self.now)
            self.assertIn("gone?", text)
            self.assertNotIn("\u202e", text)
            self.assertNotIn("doctor.config_dir", text)


if __name__ == "__main__":
    import unittest
    unittest.main()
