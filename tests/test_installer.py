"""setup and teardown of the core: every step in a temp home, launchctl, pgrep and the app are fakes."""

from __future__ import annotations

import json
import os
import plistlib
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tokentempo import claude_config, installer, locking, ownership  # noqa: E402

OLD = 1_000_000_000
LABEL = "io.github.muellerei.tokentempo.collector"


class FakeRunner:
    """Stands in for launchctl, pgrep, osascript, pkill and the app binary; remembers every call."""

    def __init__(self) -> None:
        self.calls: "list[list[str]]" = []
        self.loaded = False
        self.loaded_path: "str | None" = None  # the plist the loaded job came from, as `launchctl print` shows it
        self.loaded_program: "str | None" = None  # the program of the loaded job (`program = ...`)
        self.bootstrap_rc = 0
        self.bootout_rc = 0
        self.app_running = False
        self.unregister_rc = 0
        self.claude_missing = False
        self.claude_add_rc = 0
        self.claude_remove_rc = 0
        self.claude_json: "Path | None" = None  # where the fake claude keeps its servers, like ~/.claude.json

    def _claude(self, cmd):
        if self.claude_missing:
            return 127, ""
        if cmd[1:3] == ["mcp", "add"]:
            if self.claude_add_rc == 0 and self.claude_json is not None:
                self._servers(lambda servers: servers.__setitem__(
                    "tokentempo", {"type": "stdio", "command": cmd[-2], "args": [cmd[-1]], "env": {}}))
            return self.claude_add_rc, ""
        if cmd[1:3] == ["mcp", "remove"]:
            if self.claude_remove_rc == 0 and self.claude_json is not None:
                self._servers(lambda servers: servers.pop("tokentempo", None))
            return self.claude_remove_rc, ""
        return 0, ""

    def _servers(self, change) -> None:
        try:
            data = json.loads(self.claude_json.read_text())
        except (OSError, ValueError):
            data = {}
        change(data.setdefault("mcpServers", {}))
        self.claude_json.write_text(json.dumps(data))

    def __call__(self, cmd, timeout: float = 30.0):
        cmd = list(cmd)
        self.calls.append(cmd)
        if cmd[0] == "launchctl":
            if cmd[1] == "print":
                if not self.loaded:
                    return 113, ""
                head = "io.github.muellerei.tokentempo.collector = {\n\tactive count = 0\n"
                body = (f"\tpath = {self.loaded_path}\n" if self.loaded_path else "") + "\tstate = waiting\n"
                if self.loaded_program:
                    body += f"\n\tprogram = {self.loaded_program}\n\targuments = {{\n\t\t{self.loaded_program}\n\t}}\n"
                return 0, head + body + "}\n"
            if cmd[1] == "bootstrap":
                if self.loaded is False and self.bootstrap_rc == 0:
                    self.loaded_path = cmd[3]
                    self.loaded_program = plistlib.loads(Path(cmd[3]).read_bytes())["ProgramArguments"][0]
                self.loaded = self.loaded or self.bootstrap_rc == 0
                return self.bootstrap_rc, ""
            if cmd[1] == "bootout":
                if self.bootout_rc:
                    return self.bootout_rc, ""
                self.loaded = False
                self.loaded_path = None
                self.loaded_program = None
                return self.bootout_rc, ""
        if cmd[0] == "claude":
            return self._claude(cmd)
        if cmd[0] == "pgrep":
            return (0 if self.app_running else 1), ""
        if cmd[0] == "osascript":
            self.app_running = False
            return 0, ""
        if cmd[-1] == "--unregister-login-item":
            return self.unregister_rc, ""
        return 0, ""

    def writes(self) -> "list[list[str]]":
        return [c for c in self.calls if c[0] == "launchctl" and c[1] in ("bootout", "bootstrap")]


def snapshot(root: Path) -> "dict[str, tuple]":
    """Every path below root with its type, size and mtime; a changed or new entry shows up."""
    result = {}
    for path in sorted(root.rglob("*")):
        st = path.lstat()
        result[str(path)] = (stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns)
    return result


class InstallerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # setup remembers this variable, so the tests must not take it from the machine.
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.lay = installer.Layout(self.home, self.home / "Library/Application Support/tokentempo",
                                    self.home / ".claude")
        self.runner = FakeRunner()
        self.runner.claude_json = self.home / ".claude.json"
        self.origin = self.make_origin(self.root / "clone")
        self.pythons = [self.make_python(self.root / "py1"), self.make_python(self.root / "py2")]

    # ---- fixtures

    def make_origin(self, base: Path) -> Path:
        (base / "src/tokentempo").mkdir(parents=True)
        (base / "skills/tokentempo").mkdir(parents=True)
        (base / "src/cli.py").write_text("print('cli')\n")
        (base / "src/tokentempo/__init__.py").write_text("")
        (base / "src/tokentempo/mod.py").write_text("X = 1\n")
        (base / "skills/tokentempo/SKILL.md").write_text("skill\n")
        return base

    def make_python(self, folder: Path) -> str:
        folder.mkdir(parents=True)
        path = folder / "python3"
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        return str(path)

    def setup(self, **kw) -> installer.Result:
        args = dict(origin=self.origin, running_core=None, runner=self.runner, uid=os.getuid(), admin_gid=80,
                    candidates=self.pythons, probe=lambda path: True, now=1000.0)
        args.update(kw)
        names = ("no_statusline", "core_only", "dry_run", "guard", "mcp", "skill_link", "replace_collector")
        args["options"] = installer.Options(**{name: args.pop(name) for name in names if name in args})
        return installer.setup(self.lay, **args)

    def teardown(self, **kw) -> installer.Result:
        args = dict(runner=self.runner, sleep=lambda seconds: None, uid=os.getuid())
        args.update(kw)
        return installer.teardown(self.lay, **args)

    def settings(self, data) -> None:
        self.lay.claude.mkdir(parents=True, exist_ok=True)
        (self.lay.claude / "settings.json").write_text(json.dumps(data))

    def read_settings(self) -> dict:
        return json.loads((self.lay.claude / "settings.json").read_text())

    def record(self) -> dict:
        return json.loads((self.lay.data / "install.json").read_text())

    def statuses(self, result: installer.Result) -> "dict[str, str]":
        return {line.label: line.status for line in result.lines if line.label}

    def own_command(self) -> str:
        return f"'{self.lay.wrapper}' statusline"

    def guard_command(self) -> str:
        return f"B='{self.lay.wrapper}'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"

    def agent_hooks(self) -> "list[str]":
        return [h["command"] for e in self.read_settings().get("hooks", {}).get("PreToolUse", [])
                if "Agent" in e.get("matcher", "").split("|") for h in e["hooks"]]

    def servers(self) -> dict:
        try:
            return json.loads(self.runner.claude_json.read_text()).get("mcpServers", {})
        except (OSError, ValueError):
            return {}

    def mcp_calls(self, verb: str) -> "list[list[str]]":
        return [c for c in self.runner.calls if c[0] == "claude" and c[1:3] == ["mcp", verb]]

    def link(self) -> Path:
        return self.lay.claude / "skills" / "tokentempo"


class SetupBasicsTest(InstallerTestCase):
    def test_setup_writes_copy_wrapper_record_plist_and_statusline(self) -> None:
        result = self.setup()
        self.assertEqual(result.code, 0, [line.text for line in result.lines])
        data = self.lay.data
        self.assertEqual((data / "app/src/cli.py").read_text(), "print('cli')\n")
        self.assertTrue((data / "app/src/tokentempo/mod.py").is_file())
        self.assertTrue((data / "app/skills/tokentempo/SKILL.md").is_file())
        wrapper = data / "bin/tokentempo"
        self.assertTrue(os.access(wrapper, os.X_OK))
        self.assertEqual(stat.S_IMODE(wrapper.stat().st_mode), 0o755)
        record = self.record()
        self.assertEqual((record["version"], record["origin"], record["origin_path"], record["python"]),
                         (1, "clone", str(self.origin.resolve()), self.pythons[0]))
        self.assertEqual(record["installed_at"], 1000)
        with open(self.home / f"Library/LaunchAgents/{LABEL}.plist", "rb") as handle:
            plist = plistlib.load(handle)
        self.assertEqual(plist["ProgramArguments"], [str(wrapper), "collect"])
        self.assertEqual(self.read_settings()["statusLine"],
                         {"type": "command", "command": self.own_command(), "padding": 0})
        self.assertEqual(self.record()["wrote"], {"statusline": self.own_command()})

    def test_no_hook_mcp_or_skill_link_without_switches(self) -> None:
        self.setup()
        self.assertNotIn("hooks", self.read_settings())
        self.assertFalse((self.lay.claude / "skills").exists())
        self.assertFalse([c for c in self.runner.calls if c[0] == "claude"])

    def history_line(self, result: installer.Result) -> installer.Line:
        labels = [x.label for x in result.lines]
        self.assertGreater(labels.index("history"), labels.index("collector"))
        return [x for x in result.lines if x.label == "history"][0]

    def test_setup_reads_no_logs_and_leaves_the_first_run_to_the_collector(self) -> None:
        line = self.history_line(self.setup())
        self.assertEqual(line.status, "skipped")
        self.assertIn("background", line.text)
        self.assertFalse((self.lay.data / "session_history.json").exists())
        self.assertEqual([c[1] for c in self.runner.writes()], ["bootstrap"])

    def test_without_a_collector_the_history_names_the_command(self) -> None:
        self.runner.bootstrap_rc = 5
        line = self.history_line(self.setup())
        self.assertEqual(line.status, "skipped")
        self.assertIn("tokentempo bootstrap", line.text)
        self.assertNotIn("background", line.text)

    def test_an_existing_history_is_left_as_it_is(self) -> None:
        self.lay.data.mkdir(parents=True)
        (self.lay.data / "session_history.json").write_text("old")
        self.assertEqual(self.history_line(self.setup()).status, "unchanged")
        self.assertEqual((self.lay.data / "session_history.json").read_text(), "old")

    def test_a_failing_launchctl_bootstrap_is_a_warning_with_code_0(self) -> None:
        self.runner.bootstrap_rc = 5
        result = self.setup()
        self.assertEqual(result.code, 0)
        line = [x for x in result.lines if x.label == "collector"][0]
        self.assertEqual(line.status, "warning")
        self.assertIn("could not schedule the collector", line.text)
        self.assertTrue(line.err)

    def test_core_only_stops_after_the_record(self) -> None:
        result = self.setup(core_only=True)
        self.assertEqual(result.code, 0)
        self.assertTrue((self.lay.data / "install.json").is_file())
        self.assertTrue((self.lay.data / "bin/tokentempo").is_file())
        self.assertEqual(self.runner.calls, [])
        self.assertFalse(self.lay.claude.exists())
        self.assertFalse((self.home / "Library/LaunchAgents").exists())

    def test_no_statusline_leaves_settings_alone(self) -> None:
        result = self.setup(no_statusline=True)
        self.assertEqual(self.statuses(result)["statusline"], "skipped")
        self.assertFalse(self.lay.claude.exists())
        self.assertEqual(self.record()["wrote"], {})


class IdempotencyTest(InstallerTestCase):
    def test_second_run_changes_nothing(self) -> None:
        self.setup()
        (self.lay.data / "session_history.json").write_text("{}")  # the collector's first run
        before = snapshot(self.home)
        calls_before = len(self.runner.calls)
        result = self.setup(now=5000.0)
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual(self.record()["installed_at"], 1000)
        steps = [x for x in result.lines if x.label and x.label not in ("python", "origin", "app")]
        self.assertEqual([x.status for x in steps], ["unchanged"] * len(steps), [x.text for x in result.lines])
        self.assertEqual([c for c in self.runner.calls[calls_before:] if c[1] != "print"], [])

    def test_a_changed_file_in_the_origin_is_copied_without_a_new_version(self) -> None:
        self.setup()
        (self.origin / "src/tokentempo/mod.py").write_text("X = 2\n")
        result = self.setup(now=2000.0)
        self.assertEqual(self.statuses(result)["copy"], "ok")
        self.assertEqual((self.lay.data / "app/src/tokentempo/mod.py").read_text(), "X = 2\n")
        again = self.setup(now=3000.0)
        self.assertEqual(self.statuses(again)["copy"], "unchanged")

    def test_a_file_only_in_the_copy_is_removed(self) -> None:
        self.setup()
        (self.lay.data / "app/stale.py").write_text("old")
        result = self.setup()
        self.assertEqual(self.statuses(result)["copy"], "ok")
        self.assertFalse((self.lay.data / "app/stale.py").exists())

    def test_the_old_flat_layout_is_replaced(self) -> None:
        (self.lay.data / "app/tokentempo").mkdir(parents=True)
        (self.lay.data / "app/cli.py").write_text("old")
        self.setup()
        self.assertFalse((self.lay.data / "app/cli.py").exists())
        self.assertTrue((self.lay.data / "app/src/cli.py").is_file())

    def test_pycache_does_not_count_as_a_change(self) -> None:
        self.setup()
        cache = self.lay.data / "app/src/tokentempo/__pycache__"
        cache.mkdir()
        (cache / "mod.cpython-311.pyc").write_bytes(b"x")
        self.assertEqual(self.statuses(self.setup())["copy"], "unchanged")


class AbortAndCleanupTest(InstallerTestCase):
    def test_a_failing_copy_aborts_before_wrapper_statusline_and_plist(self) -> None:
        self.lay.data.mkdir(parents=True)
        (self.lay.data / "setup.lock").write_text("")
        self.lay.data.chmod(0o500)
        self.addCleanup(self.lay.data.chmod, 0o700)
        result = self.setup()
        self.assertEqual(result.code, 1)
        self.assertEqual(self.statuses(result)["copy"], "failed")
        self.assertNotIn("wrapper", self.statuses(result))
        self.assertFalse((self.lay.data / "bin").exists())
        self.assertFalse(self.lay.claude.exists())
        self.assertFalse((self.home / "Library/LaunchAgents").exists())

    def test_a_failing_collector_step_does_not_stop_the_statusline(self) -> None:
        (self.home / "Library").mkdir()
        (self.home / "Library/LaunchAgents").write_text("a file where a folder belongs")
        result = self.setup()
        statuses = self.statuses(result)
        self.assertEqual((result.code, statuses["collector"], statuses["statusline"]), (1, "failed", "ok"))
        self.assertIn("statusLine", self.read_settings())

    def test_an_interrupted_swap_is_healed_by_the_next_run(self) -> None:
        self.setup()
        (self.origin / "src/tokentempo/mod.py").write_text("X = 3\n")
        real_rename = os.rename
        calls = []

        def flaky(src, dst):
            calls.append(str(dst))
            if len(calls) == 2:
                raise OSError("power cut")
            return real_rename(src, dst)

        with mock.patch("tokentempo.installer.os.rename", side_effect=flaky):
            broken = self.setup()
        self.assertEqual(broken.code, 1)
        self.assertFalse((self.lay.data / "app").exists())
        self.assertEqual(len(list(self.lay.data.glob("app.old-*"))), 1)
        healed = self.setup()
        self.assertEqual(healed.code, 0)
        warnings = [x for x in healed.lines if x.label == "copy" and x.status == "warning"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("restored the copy from an interrupted run", warnings[0].text)
        self.assertEqual((self.lay.data / "app/src/tokentempo/mod.py").read_text(), "X = 3\n")
        self.assertEqual(list(self.lay.data.glob("app.*-*")), [])

    def test_leftover_new_and_old_folders_next_to_a_copy_are_removed(self) -> None:
        self.setup()
        (self.lay.data / "app.new-123").mkdir()
        (self.lay.data / "app.new-123/x").write_text("x")
        (self.lay.data / "app.old-124").mkdir()
        self.setup()
        self.assertEqual(list(self.lay.data.glob("app.*-*")), [])
        self.assertTrue((self.lay.data / "app/src/cli.py").is_file())

    def test_two_old_folders_without_a_copy_are_not_guessed(self) -> None:
        self.lay.data.mkdir(parents=True)
        (self.lay.data / "app.old-1").mkdir()
        (self.lay.data / "app.old-2").mkdir()
        result = self.setup()
        self.assertEqual(result.code, 0)
        self.assertFalse([x for x in result.lines if x.status == "warning"])
        self.assertEqual(list(self.lay.data.glob("app.*-*")), [])

    def test_a_second_setup_at_the_same_time_is_refused(self) -> None:
        self.lay.data.mkdir(parents=True)
        with locking.exclusive(self.lay.data / "setup.lock") as got:
            self.assertTrue(got)
            result = self.setup()
        self.assertEqual(result.code, 1)
        self.assertIn("failed (another setup is running)", [x.text for x in result.lines][-1].replace("setup: ", ""))
        self.assertFalse((self.lay.data / "app").exists())


    def test_an_abort_between_steps_keeps_what_was_written_so_far_for_teardown(self) -> None:
        real = self.runner.__call__

        def interrupted(cmd, timeout: float = 30.0):
            if list(cmd)[1:3] == ["mcp", "add"]:
                raise KeyboardInterrupt
            return real(cmd, timeout)

        with self.assertRaises(KeyboardInterrupt):
            self.setup(guard=True, mcp=True, skill_link=True, runner=interrupted)
        wrote = self.record()["wrote"]
        self.assertEqual(wrote["statusline"], self.own_command())
        self.assertEqual(wrote["hook"], self.guard_command())
        result = self.teardown()
        statuses = self.statuses(result)
        self.assertEqual((statuses["statusline"], statuses["hook"]), ("ok", "ok"))
        self.assertNotIn("statusLine", self.read_settings())
        self.assertEqual(self.agent_hooks(), [])


class DryRunTest(InstallerTestCase):
    def test_dry_run_writes_nothing_and_names_the_same_steps(self) -> None:
        planned = self.setup(dry_run=True)
        self.assertEqual(list(self.home.rglob("*")), [])
        self.assertEqual(self.runner.writes(), [])
        self.assertTrue(all(x.status.startswith("would") or x.status in ("ok", "", "skipped")
                            for x in planned.lines if x.label),
                        [x.text for x in planned.lines])
        real = self.setup()
        labels = lambda r: sorted({x.label for x in r.lines if x.label})  # noqa: E731
        self.assertEqual(labels(planned), labels(real))

    def test_dry_run_does_not_create_the_data_folder(self) -> None:
        self.setup(dry_run=True)
        self.assertFalse(self.lay.data.exists())


class OriginAndPythonTest(InstallerTestCase):
    def test_a_folder_without_src_cli_is_not_an_origin_and_nothing_is_written(self) -> None:
        empty = self.root / "empty"
        empty.mkdir()
        result = self.setup(origin=empty)
        self.assertEqual(result.code, 1)
        self.assertIn(f"failed (not an origin: {empty}", " ".join(x.text for x in result.lines))
        self.assertEqual(list(self.home.rglob("*")), [])

    def test_without_origin_and_record_the_copy_cannot_choose(self) -> None:
        result = self.setup(origin=None, running_core=self.lay.data / "app")
        self.assertEqual(result.code, 1)
        self.assertIn("failed (give --origin)", " ".join(x.text for x in result.lines))
        self.assertEqual(list(self.home.rglob("*")), [])

    def test_the_origin_comes_from_the_record_when_the_core_runs_from_the_copy(self) -> None:
        self.setup()
        result = self.setup(origin=None, running_core=self.lay.data / "app")
        self.assertEqual(result.code, 0)
        self.assertEqual(self.record()["origin_path"], str(self.origin.resolve()))

    def test_the_running_core_outside_the_data_folder_is_the_origin(self) -> None:
        result = self.setup(origin=None, running_core=self.origin)
        self.assertEqual(result.code, 0)
        self.assertEqual(self.record()["origin_path"], str(self.origin.resolve()))

    def test_no_usable_python_fails_before_anything_is_written(self) -> None:
        result = self.setup(candidates=[str(self.root / "missing/python3")])
        self.assertEqual(result.code, 1)
        self.assertIn("Python 3.9+ not found", " ".join(x.text for x in result.lines))
        self.assertEqual(list(self.home.rglob("*")), [])

    def test_the_first_python_that_passes_the_probe_is_chosen(self) -> None:
        self.setup(probe=lambda path: path == self.pythons[1])
        self.assertEqual(self.record()["python"], self.pythons[1])
        self.assertNotIn(self.pythons[0], (self.lay.data / "bin/tokentempo").read_text())


class TrustTest(InstallerTestCase):
    """The owner and the group are parameters, so a foreign owner can be simulated by this user."""

    def test_a_foreign_owner_of_the_origin_is_refused(self) -> None:
        result = self.setup(uid=os.getuid() + 12345)
        self.assertEqual(result.code, 1)
        self.assertIn("failed (origin not trusted:", " ".join(x.text for x in result.lines))
        self.assertEqual(list(self.home.rglob("*")), [])

    def test_a_folder_writable_for_a_foreign_group_is_refused(self) -> None:
        self.origin.chmod(0o775)
        result = self.setup(admin_gid=os.getgid() + 1)
        self.assertEqual(result.code, 1)
        self.assertIn("origin not trusted", " ".join(x.text for x in result.lines))

    def test_the_origin_itself_must_not_be_group_writable_even_for_admin(self) -> None:
        self.origin.chmod(0o775)
        result = self.setup(admin_gid=os.getgid())
        self.assertEqual(result.code, 1)

    def test_a_parent_writable_for_admin_is_accepted(self) -> None:
        parent = self.root / "shared"
        parent.mkdir()
        origin = self.make_origin(parent / "clone")
        parent.chmod(0o775)
        result = self.setup(origin=origin, admin_gid=os.getgid())
        self.assertEqual(result.code, 0, [x.text for x in result.lines])

    def test_a_parent_writable_for_a_foreign_group_is_refused(self) -> None:
        parent = self.root / "shared"
        parent.mkdir()
        origin = self.make_origin(parent / "clone")
        parent.chmod(0o775)
        self.assertEqual(self.setup(origin=origin, admin_gid=os.getgid() + 1).code, 1)

    def test_a_folder_writable_for_everybody_is_refused(self) -> None:
        self.origin.chmod(0o777)
        self.assertEqual(self.setup().code, 1)

    def test_a_group_writable_source_file_is_refused(self) -> None:
        (self.origin / "src/tokentempo/mod.py").chmod(0o664)
        self.assertEqual(self.setup(admin_gid=os.getgid()).code, 1)

    def test_everything_that_is_copied_is_checked_not_only_python_files(self) -> None:
        sub = self.origin / "src/tokentempo/sub"
        sub.mkdir()
        (sub / "x.py").write_text("")
        for kind, path in (("subfolder", sub), ("data file", self.origin / "src/tokentempo/table.json"),
                           ("skill file", self.origin / "skills/tokentempo/SKILL.md")):
            with self.subTest(kind):
                if not path.exists():
                    path.write_text("{}")
                before = path.stat().st_mode
                path.chmod(0o775 if path.is_dir() else 0o664)
                result = self.setup(admin_gid=os.getgid())
                path.chmod(before)
                self.assertEqual(result.code, 1)
                self.assertIn("origin not trusted", " ".join(x.text for x in result.lines))
                self.assertFalse(self.lay.data.exists())

    def test_a_writable_file_in_the_app_bundle_is_refused_before_anything_is_written(self) -> None:
        bundle = self.origin / "TokenTempo.app/Contents"
        (bundle / "MacOS").mkdir(parents=True)
        (bundle / "Info.plist").write_text("x")
        (bundle / "Info.plist").chmod(0o664)
        result = self.setup(admin_gid=os.getgid())
        self.assertEqual(result.code, 1)
        self.assertIn("origin not trusted", " ".join(x.text for x in result.lines))
        self.assertFalse(self.lay.data.exists())
        self.assertFalse(self.lay.bundle.exists())

    def test_the_trust_is_checked_on_the_resolved_path(self) -> None:
        shared = self.root / "shared"
        shared.mkdir()
        real = self.make_origin(shared / "clone")
        shared.chmod(0o777)
        link = self.root / "link"
        link.symlink_to(real)
        self.assertEqual(self.setup(origin=link).code, 1)

    def test_a_python_link_in_a_writable_folder_is_not_written_into_the_wrapper(self) -> None:
        # The wrapper keeps the link path, so whoever may write the folder of the link could repoint it.
        linkdir = self.root / "bin"
        linkdir.mkdir()
        link = linkdir / "python3"
        link.symlink_to(self.pythons[0])
        linkdir.chmod(0o777)
        result = self.setup(candidates=[str(link), self.pythons[1]])
        self.assertEqual(result.code, 0, [x.text for x in result.lines])
        wrapper = (self.lay.data / "bin/tokentempo").read_text()
        self.assertNotIn(str(link), wrapper)
        self.assertIn(self.pythons[1], wrapper)

    def test_a_python_link_in_a_foreign_folder_is_refused_and_a_trusted_one_kept(self) -> None:
        linkdir = self.root / "bin"
        linkdir.mkdir()
        link = linkdir / "python3"
        link.symlink_to(self.pythons[0])
        self.assertIsNone(installer.untrusted(link, os.getuid(), 80))
        self.assertIsNotNone(installer.untrusted(link, os.getuid() + 12345, 80))

    def test_a_python_in_a_group_writable_folder_is_not_written_into_the_wrapper(self) -> None:
        (self.root / "py1").chmod(0o775)
        result = self.setup(admin_gid=os.getgid() + 1)
        self.assertEqual(result.code, 0, [x.text for x in result.lines])
        wrapper = (self.lay.data / "bin/tokentempo").read_text()
        self.assertNotIn(self.pythons[0], wrapper)
        self.assertIn(self.pythons[1], wrapper)
        self.assertEqual(self.record()["python"], self.pythons[1])


class WrapperTest(InstallerTestCase):
    def run_wrapper(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["/bin/bash", str(self.lay.wrapper), *args], capture_output=True, text=True)

    def fake_cli_python(self, folder: str) -> str:
        path = self.make_python(self.root / folder)
        Path(path).write_text('#!/bin/sh\necho "py:$0 core:$1 arg:$2"\n')
        return path

    def test_the_wrapper_starts_the_copy_with_the_first_python_that_exists(self) -> None:
        good = self.fake_cli_python("good")
        self.setup(candidates=[self.pythons[0], good], probe=lambda p: True)
        os.remove(self.pythons[0])
        out = self.run_wrapper("statusline")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(f"core:{self.lay.data}/app/src/cli.py arg:statusline", out.stdout)
        self.assertIn(f"py:{good}", out.stdout)

    def test_without_any_python_the_wrapper_ends_with_127_and_a_message(self) -> None:
        self.setup()
        for path in self.pythons:
            os.remove(path)
        out = self.run_wrapper("statusline")
        self.assertEqual(out.returncode, 127)
        self.assertIn("no Python 3.9+ found", out.stderr)

    def test_a_clone_origin_never_reads_the_clone_at_run_time(self) -> None:
        self.setup()
        self.assertNotIn(str(self.origin), self.lay.wrapper.read_text())

    def test_paths_with_special_characters_are_quoted(self) -> None:
        self.lay = installer.Layout(self.home, self.root / 'da"ta $x`y', self.lay.claude)
        self.setup(candidates=[self.make_python(self.root / "p z")])
        out = subprocess.run(["/bin/bash", "-n", str(self.lay.wrapper)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('da\\"ta \\$x\\`y', self.lay.wrapper.read_text())

    def test_the_wrapper_is_replaced_atomically_with_its_final_mode(self) -> None:
        seen = []
        real_replace = os.replace

        def spy(src, dst):
            if str(dst) == str(self.lay.wrapper):
                seen.append((stat.S_IMODE(os.stat(src).st_mode), Path(src).read_text(), Path(src).parent))
            return real_replace(src, dst)

        with mock.patch("tokentempo.installer.os.replace", side_effect=spy):
            self.setup()
        self.assertEqual(len(seen), 1)
        mode, text, parent = seen[0]
        self.assertEqual(mode, 0o755)
        self.assertTrue(text.endswith("exit 127\n"))
        self.assertEqual(parent, self.lay.wrapper.parent)
        self.assertEqual(self.lay.wrapper.read_text(), text)


class StatuslineTest(InstallerTestCase):
    def chain(self) -> str:
        path = self.lay.data / "config.json"
        return json.loads(path.read_text()).get("chain_statusline_command", "") if path.exists() else ""

    def test_a_foreign_statusline_is_chained(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": "other.sh"}, "keep": 1})
        result = self.setup()
        self.assertEqual(self.chain(), "other.sh")
        self.assertIn("chained: other.sh", [x.text for x in result.lines if x.label == "statusline"][0])
        self.assertEqual(self.read_settings()["keep"], 1)
        self.assertEqual(self.read_settings()["statusLine"]["command"], self.own_command())
        self.assertEqual((self.lay.claude / "settings.json.bak-tokentempo").read_text().count("other.sh"), 1)

    def test_an_empty_config_is_not_filled_with_the_chained_command(self) -> None:
        for content in ("", " \n", "[]", "{"):
            with self.subTest(content):
                self.settings({"statusLine": {"type": "command", "command": "other.sh"}})
                before = (self.lay.claude / "settings.json").read_bytes()
                self.lay.data.mkdir(parents=True, exist_ok=True)
                (self.lay.data / "config.json").write_text(content)
                result = self.setup()
                self.assertEqual(self.statuses(result)["statusline"], "failed")
                self.assertEqual((self.lay.data / "config.json").read_text(), content)
                self.assertEqual((self.lay.claude / "settings.json").read_bytes(), before)

    def test_writing_the_statusline_keeps_an_earlier_backup(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": "other.sh"}})
        backup = self.lay.claude / "settings.json.bak-tokentempo"
        backup.write_text('{"before": "tokentempo"}')
        self.setup()
        self.assertEqual(backup.read_text(), '{"before": "tokentempo"}')

    def test_a_foreign_statusline_that_only_mentions_tokentempo_is_chained(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": "echo tokentempo-fan | cat"}})
        self.setup()
        self.assertEqual(self.chain(), "echo tokentempo-fan | cat")

    def test_a_quote_in_the_wrapper_path_does_not_break_the_command(self) -> None:
        home = self.root / "o'neil"
        home.mkdir()
        lay = installer.Layout(home, home / "data", home / ".claude")
        lay.wrapper.parent.mkdir(parents=True)
        lay.wrapper.write_text('#!/bin/sh\necho "ran $*"\n')
        lay.wrapper.chmod(0o755)
        line, command = claude_config.step_statusline(lay, False, True, {})
        self.assertEqual(line.status, "ok")
        done = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ran statusline"), done.stderr)
        self.assertEqual(ownership.own_level(command, lay, None), 1)
        self.assertEqual(ownership.own_level(f"'{lay.wrapper}' statusline", lay, None), 1)
        self.assertEqual(claude_config.step_statusline(lay, False, False, {})[0].status, "unchanged")

    def test_an_own_statusline_at_another_place_is_replaced_never_chained(self) -> None:
        self.settings({"statusLine": {"type": "command",
                                      "command": "'/old-home/Library/Application Support/tokentempo/bin/tokentempo' statusline"}})
        result = self.setup()
        self.assertEqual(self.chain(), "")
        self.assertEqual(self.read_settings()["statusLine"]["command"], self.own_command())
        self.assertEqual([x.status for x in result.lines if x.label == "statusline"], ["ok"])

    def test_an_own_statusline_under_a_custom_data_folder_stays_unchanged(self) -> None:
        self.lay = installer.Layout(self.home, self.root / "x/foo", self.lay.claude)
        self.setup()
        self.assertEqual(self.read_settings()["statusLine"]["command"], f"'{self.root}/x/foo/bin/tokentempo' statusline")
        result = self.setup()
        self.assertEqual(self.statuses(result)["statusline"], "unchanged")
        self.assertEqual(self.chain(), "")

    def test_the_home_variable_form_of_the_own_wrapper_stays_unchanged(self) -> None:
        self.lay = installer.Layout(self.home, self.home / "daten", self.lay.claude)
        for form in ("$HOME", "${HOME}", "~"):
            self.settings({"statusLine": {"type": "command", "command": f'"{form}/daten/bin/tokentempo" statusline'}})
            result = self.setup()
            self.assertEqual(self.statuses(result)["statusline"], "unchanged", form)
            self.assertEqual(self.chain(), "", form)

    def test_a_command_exactly_in_wrote_counts_as_own(self) -> None:
        self.setup()
        self.settings({"statusLine": {"type": "command", "command": "weird wrapper call"}})
        record = self.record()
        record["wrote"]["statusline"] = "weird wrapper call"
        (self.lay.data / "install.json").write_text(json.dumps(record))
        result = self.setup()
        self.assertEqual(self.statuses(result)["statusline"], "unchanged")
        self.assertEqual(self.read_settings()["statusLine"]["command"], "weird wrapper call")

    def test_settings_json_cases(self) -> None:
        for content, failed in (("", False), ("   \n", False), (None, False), ("{kaputt", True), ("[1]", True)):
            with self.subTest(content=content):
                shutil.rmtree(self.lay.claude, ignore_errors=True)
                self.lay.claude.mkdir(parents=True)
                if content is not None:
                    (self.lay.claude / "settings.json").write_text(content)
                result = self.setup()
                if failed:
                    self.assertEqual((result.code, self.statuses(result)["statusline"]), (1, "failed"))
                    self.assertEqual((self.lay.claude / "settings.json").read_text(), content)
                    self.assertFalse((self.lay.claude / "settings.json.bak-tokentempo").exists())
                else:
                    self.assertEqual(result.code, 0)
                    self.assertEqual(self.read_settings()["statusLine"]["command"], self.own_command())

    def test_a_broken_settings_file_does_not_stop_the_other_steps(self) -> None:
        self.settings({})
        (self.lay.claude / "settings.json").write_text("{kaputt")
        result = self.setup()
        self.assertEqual(self.statuses(result)["collector"], "ok")

    def test_a_statusline_without_a_command_is_replaced(self) -> None:
        self.settings({"statusLine": {"type": "text"}})
        self.setup()
        self.assertEqual(self.chain(), "")
        self.assertEqual(self.read_settings()["statusLine"]["command"], self.own_command())

    def test_takeover_of_the_statusline_written_by_install_sh(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": self.own_command(), "padding": 0}})
        result = self.setup()
        self.assertEqual(self.statuses(result)["statusline"], "unchanged")
        self.assertEqual(self.record()["wrote"], {"statusline": self.own_command()})
        down = self.teardown()
        self.assertEqual(self.statuses(down)["statusline"], "ok")
        self.assertNotIn("statusLine", self.read_settings())

    def test_no_takeover_when_a_record_already_exists(self) -> None:
        self.setup(no_statusline=True)
        self.settings({"statusLine": {"type": "command", "command": self.own_command(), "padding": 0}})
        self.setup()
        self.assertEqual(self.record()["wrote"], {})

    def test_takeover_after_a_core_only_run_of_the_statusline_from_before_the_record(self) -> None:
        # install.sh --core-only (the app build) writes the record first; the old statusline must still be taken over.
        self.settings({"statusLine": {"type": "command", "command": self.own_command(), "padding": 0}})
        self.setup(core_only=True)
        self.assertEqual(self.record()["wrote"], {})
        self.setup()
        self.assertEqual(self.record()["wrote"], {"statusline": self.own_command()})
        self.assertNotIn("statusline_pending", self.record())
        down = self.teardown()
        self.assertEqual(self.statuses(down)["statusline"], "ok")
        self.assertNotIn("statusLine", self.read_settings())

    def test_takeover_after_a_first_run_interrupted_before_the_statusline(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": self.own_command(), "padding": 0}})

        with mock.patch.object(installer, "step_collector", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.setup()
        self.setup()
        self.assertEqual(self.record()["wrote"], {"statusline": self.own_command()})
        self.assertNotIn("statusline_pending", self.record())

    def test_the_core_only_mark_ends_with_the_first_full_run(self) -> None:
        self.setup(core_only=True)
        self.setup(no_statusline=True)
        self.settings({"statusLine": {"type": "command", "command": self.own_command(), "padding": 0}})
        self.setup()
        self.assertEqual(self.record()["wrote"], {})

    def test_a_failed_first_statusline_step_can_be_retried(self) -> None:
        legacy = {"statusLine": {"type": "command", "command": self.own_command()}}
        self.settings(legacy)
        self.lay.settings.write_text("{invalid")
        self.assertEqual(self.statuses(self.setup())["statusline"], "failed")
        self.settings(legacy)
        self.assertEqual(self.setup().code, 0)
        self.assertEqual(self.record()["wrote"]["statusline"], self.own_command())
        self.assertEqual(self.teardown().code, 0)
        self.assertNotIn("statusLine", self.read_settings())

    def test_direct_teardown_after_core_only_removes_the_legacy_statusline(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": self.own_command()}})
        self.assertEqual(self.setup(core_only=True).code, 0)
        self.assertEqual(self.teardown().code, 0)
        self.assertNotIn("statusLine", self.read_settings())

    def test_teardown_keeps_a_statusline_added_after_core_only(self) -> None:
        manual = {"statusLine": {"type": "command", "command": f"echo prefix; {self.own_command()}"}}
        for followup in (None, {}, {"no_statusline": True}):
            with self.subTest(followup=followup):
                self.settings({})
                self.assertEqual(self.setup(core_only=True).code, 0)
                self.settings(manual)
                if followup is not None:
                    self.assertEqual(self.setup(**followup).code, 0)
                    self.assertEqual(self.record()["wrote"], {})
                self.assertEqual(self.statuses(self.teardown())["statusline"], "failed")
                self.assertEqual(self.read_settings(), manual)
                self.assertTrue(self.lay.wrapper.is_file())
                self.settings({})
                self.assertEqual(self.teardown().code, 0)

    def test_skipping_statusline_setup_remembers_an_existing_legacy_entry(self) -> None:
        legacy = {"statusLine": {"type": "command", "command": self.own_command()}}
        self.settings(legacy)
        self.assertEqual(self.statuses(self.setup(no_statusline=True))["statusline"], "skipped")
        self.assertEqual(self.read_settings(), legacy)
        self.assertEqual(self.teardown().code, 0)
        self.assertNotIn("statusLine", self.read_settings())

    def test_a_core_only_run_on_a_full_record_sets_no_mark(self) -> None:
        self.setup(no_statusline=True)
        self.setup(core_only=True)
        self.assertNotIn("statusline_pending", self.record())


class TeardownTest(InstallerTestCase):
    def leftovers(self) -> "tuple[list[Path], list[Path]]":
        """Leftovers of an interrupted swap: beside the copy in the data folder and beside the bundle."""
        apps = self.home / "Applications"
        apps.mkdir(exist_ok=True)
        copy = [self.lay.data / "app.new-1", self.lay.data / "app.old-2"]
        bundle = [apps / "TokenTempo.app.new-3", apps / "TokenTempo.app.old-4"]
        for path in copy + bundle:
            (path / "x").mkdir(parents=True)
        return copy, bundle

    def test_teardown_removes_the_leftovers_of_an_interrupted_copy_swap(self) -> None:
        self.setup(no_statusline=True)
        copy, bundle = self.leftovers()
        result = self.teardown()
        self.assertEqual(result.code, 0, [x.text for x in result.lines])
        self.assertEqual([p for p in copy if p.exists()], [])
        self.assertEqual([p for p in bundle if p.exists()], bundle, "the bundle stays without --purge")

    def test_purge_removes_the_leftovers_of_an_interrupted_bundle_swap_too(self) -> None:
        self.setup(no_statusline=True)
        copy, bundle = self.leftovers()
        result = self.teardown(purge=True)
        self.assertEqual(result.code, 0, [x.text for x in result.lines])
        self.assertEqual([p for p in copy + bundle if p.exists()], [])

    def test_dry_run_leaves_the_leftovers_alone_but_names_them(self) -> None:
        self.setup(no_statusline=True)
        copy, bundle = self.leftovers()
        result = self.teardown(purge=True, dry_run=True)
        self.assertEqual([p for p in copy + bundle if not p.exists()], [])
        self.assertEqual(sum(x.status == "would remove" for x in result.lines if "leftover" in (x.label or "")), 4)

    def test_teardown_removes_what_setup_wrote(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": "other.sh"}})
        self.setup()
        result = self.teardown()
        self.assertEqual(result.code, 0, [x.text for x in result.lines])
        self.assertEqual(self.read_settings()["statusLine"]["command"], "other.sh")
        self.assertIn("restored: other.sh", [x.text for x in result.lines if x.label == "statusline"][0])
        data = self.lay.data
        for gone in ("app", "bin", "install.json"):
            self.assertFalse((data / gone).exists(), gone)
        self.assertFalse((self.home / f"Library/LaunchAgents/{LABEL}.plist").exists())
        self.assertFalse(self.runner.loaded)

    def test_without_a_previous_statusline_the_entry_is_removed(self) -> None:
        self.setup()
        self.assertEqual(self.statuses(self.teardown())["statusline"], "ok")
        self.assertNotIn("statusLine", self.read_settings())

    def test_teardown_keeps_an_edited_statusline_that_still_calls_the_wrapper(self) -> None:
        self.assertEqual(self.setup().code, 0)
        settings = self.read_settings()
        settings["statusLine"]["command"] = f'echo prefix; {settings["statusLine"]["command"]}'
        self.settings(settings)
        for dry_run, purge in ((True, False), (True, True), (False, True), (False, False)):
            with self.subTest(dry_run=dry_run, purge=purge):
                result = self.teardown(dry_run=dry_run, purge=purge)
                self.assertEqual(result.code, 1)
                line = next(line for line in result.lines if line.label == "statusline")
                self.assertEqual(line.status, "failed")
                self.assertIn("still calls the installed wrapper", line.detail)
                self.assertEqual(self.read_settings(), settings)
                self.assertTrue(self.lay.wrapper.is_file())
                self.assertTrue(self.lay.record.is_file())
        settings["statusLine"]["command"] = self.record()["wrote"]["statusline"]
        self.settings(settings)
        self.assertEqual(self.teardown().code, 0)
        self.assertFalse(self.lay.wrapper.exists())

    def test_data_stays_without_purge(self) -> None:
        self.setup()
        (self.lay.data / "history.sqlite3").write_text("x")
        result = self.teardown()
        self.assertTrue((self.lay.data / "history.sqlite3").exists())
        text = "\n".join(x.text for x in result.lines)
        self.assertIn(str(self.lay.data), text)

    def test_a_foreign_statusline_with_tokentempo_in_its_command_is_kept(self) -> None:
        self.setup()
        command = "echo tokentempo is great"
        self.settings({"statusLine": {"type": "command", "command": command}})
        result = self.teardown()
        line = [x for x in result.lines if x.label == "statusline"][0]
        self.assertEqual((line.status, line.detail), ("kept", "not ours"))
        self.assertEqual(self.read_settings()["statusLine"]["command"], command)
        self.assertEqual(result.code, 0)
        self.assertFalse(self.lay.wrapper.exists())

    def test_an_equivalent_statusline_that_setup_did_not_write_is_kept_with_a_record(self) -> None:
        self.setup(no_statusline=True)
        self.settings({"statusLine": {"type": "command", "command": self.own_command()}})
        self.assertEqual(self.statuses(self.teardown())["statusline"], "failed")
        self.assertTrue(self.lay.wrapper.is_file())

    def test_without_a_record_an_equivalent_statusline_is_ours(self) -> None:
        self.settings({"statusLine": {"type": "command", "command": self.own_command()}})
        self.assertEqual(self.statuses(self.teardown())["statusline"], "ok")
        self.assertNotIn("statusLine", self.read_settings())

    def test_teardown_twice_and_without_setup_changes_nothing(self) -> None:
        empty = self.teardown()
        self.assertEqual(empty.code, 0)
        self.assertFalse(self.lay.data.exists())
        self.assertEqual(list(self.home.rglob("*")), [])
        self.assertTrue(all(x.status in ("unchanged", "skipped") for x in empty.lines if x.label),
                        [x.text for x in empty.lines])
        self.setup()
        self.teardown()
        again = self.teardown()
        self.assertEqual(again.code, 0)
        self.assertTrue(all(x.status in ("unchanged", "skipped") for x in again.lines if x.label),
                        [x.text for x in again.lines])

    def test_teardown_names_only_an_app_and_a_data_folder_that_exist_as_kept(self) -> None:
        empty = {x.label: x.text for x in self.teardown().lines if x.label}
        self.assertEqual((empty["app"], empty["data"]),
                         ("app: skipped (no app installed)", "data: skipped (no data folder)"))
        self.setup()
        self.lay.bundle.mkdir(parents=True)
        kept = {x.label: x.text for x in self.teardown().lines if x.label}
        self.assertEqual((kept["app"], kept["data"]),
                         (f"app: skipped (kept {self.lay.bundle}, --purge removes it)",
                          f"data: skipped (kept {self.lay.data}, --purge removes it)"))

    def test_purge_removes_data_the_app_and_its_folders(self) -> None:
        self.setup()
        app_id = "io.github.muellerei.tokentempo"
        extra = [self.home / "Library" / sub / app_id for sub in ("Application Support", "WebKit", "Caches")]
        prefs = self.home / f"Library/Preferences/{app_id}.plist"
        for folder in (self.lay.bundle / "Contents", *extra):
            folder.mkdir(parents=True)
        prefs.parent.mkdir(parents=True, exist_ok=True)
        prefs.write_text("<plist/>")
        result = self.teardown(purge=True)
        for gone in (self.lay.data, self.lay.bundle, prefs, *extra):
            self.assertFalse(gone.exists(), gone)
            self.assertIn(str(gone), "\n".join(x.text for x in result.lines))

    def test_purge_refuses_a_data_folder_that_contains_the_home(self) -> None:
        self.lay = installer.Layout(self.home, self.home, self.lay.claude)
        (self.home / "install.json").write_text("{}")
        (self.home / "important").write_text("x")
        result = self.teardown(purge=True)
        self.assertEqual(result.code, 1)
        self.assertTrue((self.home / "important").exists())

    def test_purge_refuses_a_data_folder_that_is_not_ours(self) -> None:
        documents = self.home / "Documents"
        documents.mkdir()
        (documents / "thesis.txt").write_text("x")
        self.lay = installer.Layout(self.home, documents, self.lay.claude)
        before = snapshot(self.home)
        result = self.teardown(purge=True)
        data = [x for x in result.lines if x.label == "data"]
        self.assertEqual((result.code, [x.status for x in data]), (1, ["failed"]))
        self.assertIn("not a tokentempo data folder", data[0].text)
        self.assertEqual(snapshot(self.home), before)

    def test_purge_accepts_a_data_folder_with_only_the_history_of_an_older_install(self) -> None:
        for name in ("history.sqlite3", "session_history.json"):
            self.lay.data.mkdir(parents=True, exist_ok=True)
            (self.lay.data / name).write_text("x")
            result = self.teardown(purge=True)
            self.assertEqual(result.code, 0, name)
            self.assertFalse(self.lay.data.exists(), name)

    def test_purge_of_a_missing_data_folder_is_not_a_failure(self) -> None:
        self.assertEqual(self.teardown(purge=True).code, 0)

    def test_a_failed_step_keeps_wrapper_copy_and_record_for_a_second_teardown(self) -> None:
        self.setup(mcp=True, guard=True, skill_link=True)
        self.runner.claude_remove_rc = 1
        first = self.teardown(purge=True)
        self.assertEqual((first.code, self.statuses(first)["mcp"]), (1, "failed"))
        for kept in ("app", "bin", "install.json"):
            self.assertTrue((self.lay.data / kept).exists(), kept)
        self.assertTrue(self.lay.data.exists())
        self.assertTrue(self.record()["wrote"]["mcp"])
        text = "\n".join(x.text for x in first.lines)
        self.assertIn("mcp failed, kept the program and the install record, run teardown again", text)
        self.runner.claude_remove_rc = 0
        second = self.teardown(purge=True)
        self.assertEqual(second.code, 0, [x.text for x in second.lines])
        self.assertEqual(self.servers(), {})
        self.assertFalse(self.lay.data.exists())

    def test_a_failed_step_in_a_dry_run_names_the_same_keep(self) -> None:
        self.setup()
        self.lay.settings.write_text("not json")
        result = self.teardown(dry_run=True)
        self.assertIn("kept the program", "\n".join(x.text for x in result.lines))

    def test_the_login_item_is_unregistered_through_the_app(self) -> None:
        exe = self.lay.bundle / "Contents/MacOS/tokentempo-app"
        exe.parent.mkdir(parents=True)
        exe.write_text("")
        exe.chmod(0o755)
        result = self.teardown()
        self.assertEqual(self.statuses(result)["login item"], "ok")
        self.assertIn([str(exe), "--unregister-login-item"], self.runner.calls)

    def test_a_failed_unregister_is_a_warning_with_the_manual_hint_and_code_0(self) -> None:
        exe = self.lay.bundle / "Contents/MacOS/tokentempo-app"
        exe.parent.mkdir(parents=True)
        exe.write_text("")
        exe.chmod(0o755)
        self.runner.unregister_rc = 1
        result = self.teardown()
        line = [x for x in result.lines if x.label == "login item"][0]
        self.assertEqual((result.code, line.status), (0, "warning"))
        self.assertIn("System Settings", line.text)
        self.assertTrue(line.err)

    def test_a_deleted_app_that_ran_once_still_gets_the_hint_even_with_purge(self) -> None:
        marker = self.home / "Library/Application Support/io.github.muellerei.tokentempo/first-run-done"
        marker.parent.mkdir(parents=True)
        marker.write_text("")
        result = self.teardown(purge=True)
        self.assertIn("System Settings", "\n".join(x.text for x in result.lines if x.err))
        self.assertFalse(marker.exists())

    def test_no_hint_when_the_app_never_ran(self) -> None:
        self.assertNotIn("System Settings", "\n".join(x.text for x in self.teardown().lines))

    def test_a_running_app_is_asked_to_quit_first(self) -> None:
        self.runner.app_running = True
        self.teardown()
        self.assertTrue(any(c[0] == "osascript" and 'io.github.muellerei.tokentempo" to quit' in c[-1]
                            for c in self.runner.calls))

    def test_no_quit_when_the_app_is_not_running(self) -> None:
        self.teardown()
        self.assertFalse([c for c in self.runner.calls if c[0] in ("osascript", "pkill")])

    def test_a_failing_bootout_keeps_the_installation_for_retry(self) -> None:
        self.setup()
        self.runner.bootout_rc = 5
        result = self.teardown(purge=True)
        self.assertEqual((result.code, self.statuses(result)["collector"]), (1, "failed"))
        self.assertTrue(self.runner.loaded)
        for path in (self.lay.plist, self.lay.wrapper, self.lay.app, self.lay.record):
            self.assertTrue(path.exists(), path)
        self.runner.bootout_rc = 0
        self.assertEqual(self.teardown(purge=True).code, 0)
        self.assertFalse(self.runner.loaded)
        self.assertFalse(self.lay.plist.exists())
        self.assertFalse(self.lay.data.exists())

    def test_dry_run_changes_nothing(self) -> None:
        self.setup()
        before = snapshot(self.home)
        calls = len(self.runner.calls)
        result = self.teardown(dry_run=True)
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual([c for c in self.runner.calls[calls:] if c[0] != "pgrep" and c[1:2] != ["print"]], [])
        self.assertIn("would remove", [x.status for x in result.lines])

    def test_teardown_is_refused_while_a_setup_runs(self) -> None:
        self.setup()
        with locking.exclusive(self.lay.data / "setup.lock") as got:
            self.assertTrue(got)
            result = self.teardown()
        self.assertEqual(result.code, 1)
        self.assertTrue((self.lay.data / "app").exists())


class TeardownFromTheCopyTest(unittest.TestCase):
    """The real thing: teardown runs from the copy it deletes and must still end with its full output."""

    def test_teardown_from_the_copy_ends_with_0_and_full_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            repo = Path(__file__).resolve().parent.parent
            shims = root / "shims"
            shims.mkdir()
            for name in ("launchctl", "pgrep"):
                (shims / name).write_text("#!/bin/sh\nexit 1\n")
                (shims / name).chmod(0o755)
            env = {"HOME": str(home), "PATH": f"{shims}:/usr/bin:/bin"}
            first = subprocess.run([sys.executable, str(repo / "src/cli.py"), "setup", "--origin", str(repo),
                                    "--core-only"], env=env, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            data = home / "Library/Application Support/tokentempo"
            copy_cli = data / "app/src/cli.py"
            self.assertTrue(copy_cli.is_file())
            done = subprocess.run([sys.executable, str(copy_cli), "teardown"], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertFalse((data / "app").exists())
            self.assertFalse((data / "bin").exists())
            self.assertIn("install.json ok", done.stdout)
            self.assertIn("data:", done.stdout)


class StableOriginTest(unittest.TestCase):
    def test_a_cellar_path_becomes_the_opt_path_for_both_prefixes(self) -> None:
        for prefix in ("/opt/homebrew", "/usr/local"):
            self.assertEqual(installer.stable_origin(Path(f"{prefix}/Cellar/tokentempo/0.2.0/libexec")),
                             Path(f"{prefix}/opt/tokentempo/libexec"))

    def test_a_revision_suffix_in_the_version_folder_does_not_matter(self) -> None:
        self.assertEqual(installer.stable_origin(Path("/opt/homebrew/Cellar/tokentempo/0.2.0_1/libexec")),
                         Path("/opt/homebrew/opt/tokentempo/libexec"))

    def test_the_version_folder_alone_maps_to_the_formula_link(self) -> None:
        self.assertEqual(installer.stable_origin(Path("/opt/homebrew/Cellar/tokentempo/0.2.0")),
                         Path("/opt/homebrew/opt/tokentempo"))

    def test_other_paths_stay_as_they_are(self) -> None:
        for path in ("/opt/homebrew/opt/tokentempo/libexec", "/Users/x/work/tokentempo",
                     "/opt/homebrew/Cellar/other/1.0/libexec", "/opt/homebrew/Cellar/tokentempo"):
            self.assertEqual(installer.stable_origin(Path(path)), Path(path), path)

    def test_the_kind_is_homebrew_only_below_opt_tokentempo_of_a_prefix_with_a_cellar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "prefix"
            (prefix / "opt/tokentempo/libexec").mkdir(parents=True)
            self.assertEqual(installer.origin_kind(prefix / "opt/tokentempo/libexec"), "clone")
            (prefix / "Cellar").mkdir()
            self.assertEqual(installer.origin_kind(prefix / "opt/tokentempo/libexec"), "homebrew")
            self.assertEqual(installer.origin_kind(prefix / "opt/tokentempo"), "homebrew")
            self.assertEqual(installer.origin_kind(prefix / "Cellar/tokentempo/0.2.0/libexec"), "clone")
            self.assertEqual(installer.origin_kind(prefix / "opt/other/tokentempo"), "clone")
            self.assertEqual(installer.origin_kind(Path(tmp) / "work/tokentempo"), "clone")

    def test_a_clone_below_a_folder_called_opt_is_not_homebrew(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "opt/tokentempo"
            (clone / "src").mkdir(parents=True)
            self.assertEqual(installer.origin_kind(clone), "clone")


class HomebrewTestCase(InstallerTestCase):
    """A fake Homebrew prefix: Cellar/tokentempo/<version>/libexec, and opt/tokentempo as the link to the version."""

    def setUp(self) -> None:
        super().setUp()
        self.prefix = (self.root / "prefix").resolve()
        self.cellar = self.install_version("0.2.0")
        self.opt_origin = self.prefix / "opt/tokentempo/libexec"

    def install_version(self, version: str) -> Path:
        keg = self.prefix / "Cellar/tokentempo" / version
        self.make_origin(keg / "libexec")
        opt = self.prefix / "opt/tokentempo"
        opt.parent.mkdir(parents=True, exist_ok=True)
        if opt.is_symlink():
            opt.unlink()
        opt.symlink_to(keg)
        return keg / "libexec"

    def setup_from_brew(self, **kw) -> installer.Result:
        return self.setup(origin=None, running_core=self.cellar, **kw)

    def make_bundle(self, folder: Path, marker: str = "one") -> Path:
        bundle = folder / "TokenTempo.app"
        (bundle / "Contents/MacOS").mkdir(parents=True, exist_ok=True)
        (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "0.2.0"}))
        exe = bundle / "Contents/MacOS/tokentempo-app"
        exe.write_text(f"#!/bin/sh\necho {marker}\n")
        exe.chmod(0o755)
        return bundle


class HomebrewOriginTest(HomebrewTestCase):
    def test_a_cellar_core_is_stored_as_the_opt_path_with_origin_homebrew(self) -> None:
        result = self.setup_from_brew()
        self.assertEqual(result.code, 0, [x.text for x in result.lines])
        record = self.record()
        self.assertEqual((record["origin"], record["origin_path"]), ("homebrew", str(self.opt_origin)))
        self.assertEqual((self.lay.app / "src/cli.py").read_text(), "print('cli')\n")

    def test_a_cellar_path_given_with_origin_is_stored_as_the_opt_path_too(self) -> None:
        self.setup(origin=self.cellar)
        self.assertEqual(self.record()["origin_path"], str(self.opt_origin))

    def test_an_upgrade_keeps_the_record_and_prints_no_change(self) -> None:
        self.setup_from_brew()
        before = self.record()
        self.cellar = self.install_version("0.2.0_1")
        result = self.setup_from_brew(now=9000.0)
        self.assertNotIn("origin changed", " ".join(x.text for x in result.lines))
        self.assertEqual(self.record(), before)

    def test_the_wrapper_reads_opt_first_and_the_copy_second(self) -> None:
        self.setup_from_brew()
        lines = self.lay.wrapper.read_text().splitlines()
        core = [i for i, x in enumerate(lines) if x.startswith("CORE=")]
        self.assertEqual(lines[core[0]], f'CORE="{self.opt_origin}/src/cli.py"')
        self.assertEqual(lines[core[0] + 1], f'[ -f "$CORE" ] || CORE="{self.lay.app}/src/cli.py"')

    def run_wrapper(self) -> subprocess.CompletedProcess:
        return subprocess.run(["/bin/bash", str(self.lay.wrapper), "x"], capture_output=True, text=True)

    def test_the_wrapper_starts_opt_and_after_removal_the_copy(self) -> None:
        good = self.make_python(self.root / "echo")
        Path(good).write_text('#!/bin/sh\necho "core:$1"\n')
        self.setup_from_brew(candidates=[good])
        self.assertEqual(self.run_wrapper().stdout.strip(), f"core:{self.opt_origin}/src/cli.py")
        shutil.rmtree(self.prefix / "Cellar")
        (self.prefix / "opt/tokentempo").unlink()  # brew uninstall
        out = self.run_wrapper()
        self.assertEqual((out.returncode, out.stdout.strip()), (0, f"core:{self.lay.app}/src/cli.py"))

    def test_a_clone_wrapper_never_names_opt(self) -> None:
        self.setup()
        self.assertNotIn("/opt/", self.lay.wrapper.read_text())
        self.assertEqual(self.record()["origin"], "clone")

    def test_switching_clone_to_homebrew_and_back_says_so_each_time(self) -> None:
        def changes(result: installer.Result) -> "list[str]":
            return [x.text for x in result.lines if x.text.startswith("origin changed")]

        self.assertEqual(changes(self.setup()), [])
        first = self.setup_from_brew()
        self.assertEqual(changes(first), ["origin changed: clone \u2192 homebrew"])
        self.assertEqual(first.lines[0].text, "origin changed: clone \u2192 homebrew")
        self.assertEqual(self.record()["origin"], "homebrew")
        self.assertEqual(changes(self.setup_from_brew()), [])
        back = self.setup()
        self.assertEqual(changes(back), ["origin changed: homebrew \u2192 clone"])
        self.assertEqual(self.record()["origin"], "clone")
        self.assertNotIn("/opt/", self.lay.wrapper.read_text())

    def test_the_change_line_is_not_an_error_and_dry_run_shows_it(self) -> None:
        self.setup()
        result = self.setup_from_brew(dry_run=True)
        self.assertEqual(result.lines[0].text, "origin changed: clone \u2192 homebrew")
        self.assertFalse(result.lines[0].err)
        self.assertEqual(self.record()["origin"], "clone")

    def test_a_failing_origin_prints_no_change_line(self) -> None:
        self.setup()
        result = self.setup(origin=self.root / "empty")
        self.assertNotIn("origin changed", " ".join(x.text for x in result.lines))


class SyncFallbackCopyTest(HomebrewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.setup_from_brew()

    def sync(self, core: "Path | None" = None) -> str:
        return installer.sync_fallback_copy(self.lay, core or self.cellar)

    def test_a_changed_origin_file_reaches_the_copy(self) -> None:
        (self.cellar / "src/tokentempo/mod.py").write_text("X = 2\n")
        self.assertEqual(self.sync(), "ok")
        self.assertEqual((self.lay.app / "src/tokentempo/mod.py").read_text(), "X = 2\n")
        self.assertEqual([p.name for p in self.lay.data.glob("app.*")], [])

    def test_a_new_and_a_removed_origin_file_reach_the_copy(self) -> None:
        (self.cellar / "src/tokentempo/new.py").write_text("Y = 1\n")
        (self.cellar / "src/tokentempo/mod.py").unlink()
        self.assertEqual(self.sync(), "ok")
        self.assertTrue((self.lay.app / "src/tokentempo/new.py").is_file())
        self.assertFalse((self.lay.app / "src/tokentempo/mod.py").exists())

    def test_an_equal_copy_is_not_touched(self) -> None:
        before = snapshot(self.lay.data)
        self.assertEqual(self.sync(), "unchanged")
        self.assertEqual(snapshot(self.lay.data), before)

    def test_a_missing_copy_is_made_again(self) -> None:
        shutil.rmtree(self.lay.app)
        self.assertEqual(self.sync(), "ok")
        self.assertTrue((self.lay.app / "src/cli.py").is_file())

    def test_pycache_in_the_origin_is_not_a_difference(self) -> None:
        cache = self.cellar / "src/tokentempo/__pycache__"
        cache.mkdir()
        (cache / "mod.cpython-311.pyc").write_bytes(b"x")
        self.assertEqual(self.sync(), "unchanged")

    def test_a_clone_record_never_syncs(self) -> None:
        self.setup()
        (self.origin / "src/tokentempo/mod.py").write_text("X = 3\n")
        before = snapshot(self.lay.data)
        self.assertEqual(self.sync(core=self.origin), "skipped")
        self.assertEqual(snapshot(self.lay.data), before)

    def test_a_core_that_is_not_the_origin_never_syncs(self) -> None:
        (self.cellar / "src/tokentempo/mod.py").write_text("X = 2\n")
        self.assertEqual(self.sync(core=self.lay.app), "skipped")
        self.assertEqual((self.lay.app / "src/tokentempo/mod.py").read_text(), "X = 1\n")

    def test_without_a_record_it_skips(self) -> None:
        self.lay.record.unlink()
        self.assertEqual(self.sync(), "skipped")

    def test_teardown_before_lock_acquisition_prevents_sync(self) -> None:
        (self.cellar / "src/tokentempo/mod.py").write_text("X = 2\n")
        exclusive = locking.exclusive

        def lock_after_teardown(path, **kwargs):
            with mock.patch.object(locking, "exclusive", exclusive):
                self.assertEqual(self.teardown().code, 0)
            return exclusive(path, **kwargs)

        with mock.patch.object(locking, "exclusive", side_effect=lock_after_teardown):
            self.assertEqual(self.sync(), "skipped")
        self.assertFalse(self.lay.app.exists())

    def test_collector_rejects_the_lock_removed_by_purge(self) -> None:
        opened = threading.Event()
        resume = threading.Event()
        acquire = locking._acquire
        setup_thread = threading.current_thread()
        module = "src/tokentempo/mod.py"

        def wait_on_old_lock(lock):
            if threading.current_thread() is not setup_thread:
                opened.set()
                self.assertTrue(resume.wait(5))
            return acquire(lock)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with mock.patch.object(locking, "_acquire", side_effect=wait_on_old_lock):
                collector = pool.submit(self.sync)

                def during_setup(*args) -> list:
                    # Setup holds the new lock and has already written the new install record.
                    (self.cellar / module).write_text("X = 2\n")
                    resume.set()
                    self.assertEqual(collector.result(timeout=5), "busy")
                    self.assertEqual((self.lay.app / module).read_text(), "X = 1\n")
                    return [installer.Line("collector", "unchanged")]

                try:
                    self.assertTrue(opened.wait(5))
                    self.assertEqual(self.teardown(purge=True).code, 0)
                    with mock.patch.object(installer, "step_collector", side_effect=during_setup):
                        self.assertEqual(self.setup_from_brew().code, 0)
                finally:
                    resume.set()

    def test_a_busy_lock_skips_and_changes_nothing(self) -> None:
        (self.cellar / "src/tokentempo/mod.py").write_text("X = 2\n")
        with mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            with locking.exclusive(self.lay.lock) as got:
                self.assertTrue(got)
                self.assertEqual(self.sync(), "busy")
        self.assertEqual((self.lay.app / "src/tokentempo/mod.py").read_text(), "X = 1\n")

    def test_leftovers_next_to_an_equal_copy_are_removed(self) -> None:
        (self.lay.data / "app.new-123/src").mkdir(parents=True)
        (self.lay.data / "app.old-456").mkdir()
        self.assertEqual(self.sync(), "ok")
        self.assertEqual([p.name for p in self.lay.data.glob("app.*")], [])
        self.assertTrue((self.lay.app / "src/cli.py").is_file())

    def test_a_copy_missing_after_an_interrupted_swap_is_restored(self) -> None:
        os.rename(self.lay.app, self.lay.data / "app.old-123")
        self.assertEqual(self.sync(), "ok")
        self.assertTrue((self.lay.app / "src/cli.py").is_file())
        self.assertEqual([p.name for p in self.lay.data.glob("app.*")], [])

    def test_an_origin_that_is_gone_skips(self) -> None:
        shutil.rmtree(self.cellar / "src")
        self.assertEqual(self.sync(), "skipped")
        self.assertTrue((self.lay.app / "src/cli.py").is_file())

    def test_a_failure_while_swapping_propagates_for_the_caller_to_catch(self) -> None:
        (self.cellar / "src/tokentempo/mod.py").write_text("X = 2\n")
        with mock.patch.object(installer, "replace_tree", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.sync()


class AppBundleStepTest(HomebrewTestCase):
    def bundle_step(self, **kw) -> installer.Result:
        return self.setup_from_brew(**kw)

    def test_a_built_bundle_is_copied_and_the_second_run_is_unchanged(self) -> None:
        self.make_bundle(self.cellar)
        first = self.bundle_step()
        self.assertEqual(self.statuses(first)["app"], "ok")
        exe = self.home / "Applications/TokenTempo.app/Contents/MacOS/tokentempo-app"
        self.assertTrue(os.access(exe, os.X_OK))
        before = snapshot(self.home / "Applications")
        second = self.bundle_step(now=9000.0)
        self.assertEqual(self.statuses(second)["app"], "unchanged")
        self.assertEqual(snapshot(self.home / "Applications"), before)

    def test_a_changed_bundle_is_swapped_without_leftovers(self) -> None:
        bundle = self.make_bundle(self.cellar)
        self.bundle_step()
        (bundle / "Contents/MacOS/tokentempo-app").write_text("#!/bin/sh\necho two\n")
        result = self.bundle_step()
        self.assertEqual(self.statuses(result)["app"], "ok")
        copy = self.home / "Applications/TokenTempo.app/Contents/MacOS/tokentempo-app"
        self.assertIn("echo two", copy.read_text())
        self.assertEqual(sorted(p.name for p in (self.home / "Applications").iterdir()), ["TokenTempo.app"])

    def test_the_bundle_of_a_running_app_can_be_replaced(self) -> None:
        bundle = self.make_bundle(self.cellar)
        self.bundle_step()
        running = open(self.home / "Applications/TokenTempo.app/Contents/MacOS/tokentempo-app")
        self.addCleanup(running.close)
        (bundle / "Contents/MacOS/tokentempo-app").write_text("#!/bin/sh\necho two\n")
        self.assertEqual(self.statuses(self.bundle_step())["app"], "ok")
        self.assertIn("echo one", running.read())  # the process keeps what it has open

    def test_without_a_bundle_the_step_is_skipped(self) -> None:
        result = self.bundle_step()
        line = [x for x in result.lines if x.label == "app"][0]
        self.assertEqual((line.status, line.detail), ("skipped", "no app built"))
        self.assertFalse((self.home / "Applications").exists())

    def test_the_clone_origin_gets_the_same_step(self) -> None:
        self.make_bundle(self.origin)
        self.assertEqual(self.statuses(self.setup())["app"], "ok")
        self.assertTrue((self.home / "Applications/TokenTempo.app/Contents/Info.plist").is_file())

    def test_dry_run_and_core_only_leave_the_applications_folder_alone(self) -> None:
        self.make_bundle(self.cellar)
        dry = self.bundle_step(dry_run=True)
        self.assertEqual(self.statuses(dry)["app"], "would write")
        self.bundle_step(core_only=True)
        self.assertFalse((self.home / "Applications").exists())

    def test_leftovers_of_an_interrupted_bundle_swap_are_cleaned(self) -> None:
        self.make_bundle(self.cellar)
        self.bundle_step()
        apps = self.home / "Applications"
        (apps / "TokenTempo.app.new-9").mkdir()
        os.rename(apps / "TokenTempo.app", apps / "TokenTempo.app.old-9")
        self.bundle_step()
        self.assertEqual(sorted(p.name for p in apps.iterdir()), ["TokenTempo.app"])

    def test_a_failing_copy_is_failed_but_the_other_steps_ran(self) -> None:
        self.make_bundle(self.cellar)
        with mock.patch.object(installer.shutil, "copytree", side_effect=OSError("no space")):
            result = self.bundle_step()
        self.assertEqual(self.statuses(result)["app"], "failed")
        self.assertEqual(self.statuses(result)["statusline"], "ok")
        self.assertEqual(result.code, 1)

    def test_teardown_keeps_the_bundle_without_purge_and_removes_it_with_purge(self) -> None:
        self.make_bundle(self.cellar)
        self.bundle_step()
        (self.lay.data / "history.sqlite3").write_text("x")  # the collector's first run
        self.teardown()
        self.assertTrue((self.home / "Applications/TokenTempo.app").exists())
        self.teardown(purge=True)
        self.assertFalse((self.home / "Applications/TokenTempo.app").exists())


class LayoutTest(unittest.TestCase):
    def test_the_layout_does_not_create_the_data_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TOKENTEMPO_HOME": str(Path(tmp) / "x")}):
                lay = installer.layout(Path(tmp))
            self.assertEqual(lay.data, Path(tmp) / "x")
            self.assertFalse((Path(tmp) / "x").exists())

    def test_claude_config_dir_moves_the_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(Path(tmp) / "cc")}):
                self.assertEqual(installer.layout(Path(tmp)).claude, Path(tmp) / "cc")


if __name__ == "__main__":
    unittest.main()


class GuardSwitchTest(InstallerTestCase):
    def test_null_hooks_are_treated_as_empty_in_dry_run_and_setup(self) -> None:
        self.settings({"hooks": None})
        self.assertEqual(self.statuses(self.setup(guard=True, dry_run=True))["hook"], "would write")
        self.assertIsNone(self.read_settings()["hooks"])
        self.assertEqual(self.statuses(self.setup(guard=True))["hook"], "ok")
        self.assertEqual(len(self.agent_hooks()), 1)

    VARIABLE_HOOK = ('B="$HOME/Library/Application Support/tokentempo/bin/tokentempo"; [ -x "$B" ] || exit 0; '
          '"$B" guard || exit 0')

    def agent_entry(self, command: str, matcher: str = "Agent") -> dict:
        return {"matcher": matcher, "hooks": [{"type": "command", "timeout": 3, "command": command}]}

    def test_the_hook_from_the_docs_is_written_and_remembered(self) -> None:
        result = self.setup(guard=True)
        self.assertEqual(self.statuses(result)["hook"], "ok")
        self.assertEqual(self.read_settings()["hooks"]["PreToolUse"],
                         [{"matcher": "Agent", "hooks": [{"type": "command", "timeout": 3,
                                                          "command": self.guard_command()}]}])
        self.assertEqual(self.record()["wrote"]["hook"], self.guard_command())

    def test_without_the_switch_no_hook_and_no_permission(self) -> None:
        self.setup()
        self.assertNotIn("hooks", self.read_settings())
        self.assertNotIn("permissions", self.read_settings())
        self.setup(guard=True)
        self.assertNotIn("permissions", self.read_settings())

    def test_the_second_run_is_unchanged_and_writes_nothing(self) -> None:
        self.setup(guard=True)
        before = snapshot(self.home)
        result = self.setup(guard=True, now=5000.0)
        self.assertEqual(self.statuses(result)["hook"], "unchanged")
        self.assertEqual(snapshot(self.home), before)

    def test_foreign_hooks_and_other_events_stay(self) -> None:
        foreign = self.agent_entry("other-guard.sh")
        other_matcher = {"matcher": "Bash", "hooks": [{"type": "command", "command": "bash-hook.sh"}]}
        self.settings({"hooks": {"PreToolUse": [foreign, other_matcher], "Stop": [{"hooks": []}]},
                       "theme": "dark"})
        self.setup(guard=True)
        settings = self.read_settings()
        self.assertEqual(settings["hooks"]["PreToolUse"][:2], [foreign, other_matcher])
        self.assertEqual(self.agent_hooks(), ["other-guard.sh", self.guard_command()])
        self.assertEqual(settings["hooks"]["Stop"], [{"hooks": []}])
        self.assertEqual(settings["theme"], "dark")

    def test_a_hook_with_the_wrapper_in_a_variable_is_equivalent_and_not_remembered(self) -> None:
        self.settings({"hooks": {"PreToolUse": [self.agent_entry(self.VARIABLE_HOOK)]}})
        before = self.read_settings()
        result = self.setup(guard=True, no_statusline=True)
        self.assertEqual(self.statuses(result)["hook"], "unchanged")
        self.assertEqual(self.read_settings(), before)
        self.assertNotIn("hook", self.record()["wrote"])

    def test_tilde_and_double_quotes_are_equivalent_too(self) -> None:
        command = (f'B="~/{self.lay.wrapper.relative_to(self.home)}"; [ -x "$B" ] || exit 0; "$B" guard || exit 0')
        self.settings({"hooks": {"PreToolUse": [self.agent_entry(command)]}})
        self.assertEqual(self.statuses(self.setup(guard=True))["hook"], "unchanged")
        self.assertEqual(self.agent_hooks(), [command])

    def test_an_own_hook_at_another_place_is_replaced_never_doubled(self) -> None:
        old = "B='/old/home/Library/tokentempo/bin/tokentempo'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"
        self.settings({"hooks": {"PreToolUse": [self.agent_entry(old)]}})
        self.assertEqual(self.statuses(self.setup(guard=True))["hook"], "ok")
        self.assertEqual(self.agent_hooks(), [self.guard_command()])

    def test_a_foreign_hook_that_only_mentions_tokentempo_and_guard_is_not_equivalent(self) -> None:
        foreign = self.agent_entry("echo tokentempo guard")
        self.settings({"hooks": {"PreToolUse": [foreign]}})
        self.setup(guard=True)
        self.assertEqual(self.agent_hooks(), ["echo tokentempo guard", self.guard_command()])

    def test_the_wrapper_without_the_exit_guard_is_not_equivalent(self) -> None:
        bare = f"'{self.lay.wrapper}' guard"
        self.settings({"hooks": {"PreToolUse": [self.agent_entry(bare)]}})
        self.setup(guard=True)
        self.assertEqual(self.agent_hooks(), [bare, self.guard_command()])

    def test_a_hook_on_another_matcher_does_not_count(self) -> None:
        self.settings({"hooks": {"PreToolUse": [self.agent_entry(self.guard_command(), matcher="Bash")]}})
        self.setup(guard=True)
        self.assertEqual(self.agent_hooks(), [self.guard_command()])

    def test_a_broken_hooks_value_fails_and_leaves_the_file_alone(self) -> None:
        for broken in ({"hooks": []}, {"hooks": {"PreToolUse": {}}}):
            self.settings(broken)
            raw = (self.lay.claude / "settings.json").read_bytes()
            result = self.setup(guard=True, no_statusline=True)
            self.assertEqual(self.statuses(result)["hook"], "failed")
            self.assertEqual(result.code, 1)
            self.assertEqual((self.lay.claude / "settings.json").read_bytes(), raw)

    def test_a_broken_settings_file_fails_the_hook_but_not_the_rest(self) -> None:
        self.lay.claude.mkdir(parents=True)
        (self.lay.claude / "settings.json").write_text("{nope")
        result = self.setup(guard=True, mcp=True)
        self.assertEqual(self.statuses(result)["hook"], "failed")
        self.assertEqual(self.statuses(result)["mcp"], "ok")
        self.assertEqual((self.lay.claude / "settings.json").read_text(), "{nope")

    def test_teardown_removes_only_our_hook_and_keeps_the_rest(self) -> None:
        foreign = self.agent_entry("other-guard.sh")
        self.settings({"hooks": {"PreToolUse": [foreign]}})
        self.setup(guard=True)
        result = self.teardown()
        self.assertEqual(self.statuses(result)["hook"], "ok")
        self.assertEqual(self.read_settings()["hooks"], {"PreToolUse": [foreign]})

    def test_teardown_keeps_an_equivalent_hook_of_someone_else_next_to_ours(self) -> None:
        self.setup(guard=True)
        settings = self.read_settings()
        settings["hooks"]["PreToolUse"].append(self.agent_entry(self.VARIABLE_HOOK))
        self.settings(settings)
        result = self.teardown()
        self.assertEqual(self.statuses(result)["hook"], "ok")
        self.assertEqual(self.agent_hooks(), [self.VARIABLE_HOOK])

    def test_teardown_reports_an_equivalent_hook_as_kept_when_ours_is_gone(self) -> None:
        self.setup(guard=True)
        settings = self.read_settings()
        settings["hooks"]["PreToolUse"] = [self.agent_entry(self.VARIABLE_HOOK)]
        self.settings(settings)
        result = self.teardown()
        self.assertEqual(self.statuses(result)["hook"], "kept")
        self.assertEqual(self.agent_hooks(), [self.VARIABLE_HOOK])

    def test_teardown_drops_the_containers_it_emptied(self) -> None:
        self.setup(guard=True)
        self.teardown()
        self.assertNotIn("hooks", self.read_settings())

    def test_teardown_keeps_a_hook_that_setup_did_not_write(self) -> None:
        self.setup()
        self.settings({**self.read_settings(), "hooks": {"PreToolUse": [self.agent_entry(self.guard_command())]}})
        result = self.teardown()
        self.assertEqual(self.statuses(result)["hook"], "kept")
        self.assertEqual(self.agent_hooks(), [self.guard_command()])

    def test_teardown_keeps_a_hook_that_was_changed_after_setup(self) -> None:
        self.setup(guard=True)
        settings = self.read_settings()
        settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = "/opt/tokentempo-fork/guard.sh guard"
        self.settings(settings)
        result = self.teardown()
        self.assertEqual(self.statuses(result)["hook"], "kept")
        self.assertEqual(self.agent_hooks(), ["/opt/tokentempo-fork/guard.sh guard"])

    def test_dry_run_writes_nothing(self) -> None:
        self.setup()
        before = snapshot(self.home)
        result = self.setup(guard=True, dry_run=True)
        self.assertEqual(self.statuses(result)["hook"], "would write")
        self.assertEqual(snapshot(self.home), before)

    def test_the_settings_follow_the_config_dir(self) -> None:
        self.lay = installer.Layout(self.home, self.lay.data, self.root / "cfg")
        self.setup(guard=True)
        self.assertEqual(self.agent_hooks(), [self.guard_command()])
        self.assertFalse((self.home / ".claude").exists())


class McpSwitchTest(InstallerTestCase):
    def own_entry(self, command=None) -> dict:
        return {"type": "stdio", "command": command or str(self.lay.wrapper), "args": ["mcp"], "env": {}}

    def put(self, entry) -> None:
        self.runner.claude_json.write_text(json.dumps({"mcpServers": {"tokentempo": entry}, "keep": 1}))

    def test_claude_mcp_add_is_called_with_the_wrapper(self) -> None:
        result = self.setup(mcp=True)
        self.assertEqual(self.statuses(result)["mcp"], "ok")
        self.assertEqual(self.mcp_calls("add"),
                         [["claude", "mcp", "add", "--scope", "user", "tokentempo", "--", str(self.lay.wrapper),
                           "mcp"]])
        self.assertTrue(self.record()["wrote"]["mcp"])

    def test_the_output_names_what_the_server_tells_agents(self) -> None:
        text = " ".join(x.text for x in self.setup(mcp=True).lines).lower()
        self.assertIn("project paths", text)
        self.assertIn("every connected agent", text)

    def test_the_second_run_does_not_add_again(self) -> None:
        self.setup(mcp=True)
        result = self.setup(mcp=True, now=5000.0)
        self.assertEqual(self.statuses(result)["mcp"], "unchanged")
        self.assertEqual(len(self.mcp_calls("add")), 1)

    def test_without_the_switch_claude_is_never_called(self) -> None:
        self.setup()
        self.assertFalse([c for c in self.runner.calls if c[0] == "claude"])

    def test_without_claude_the_step_is_skipped_with_code_0(self) -> None:
        self.runner.claude_missing = True
        result = self.setup(mcp=True)
        self.assertEqual(self.statuses(result)["mcp"], "skipped")
        self.assertEqual(result.code, 0)
        self.assertIn("claude mcp add", [x.text for x in result.lines if x.label == "mcp"][0])
        self.assertNotIn("mcp", self.record()["wrote"])

    def test_the_hint_without_claude_can_be_pasted_into_a_shell(self) -> None:
        # The default data folder has a space ("Application Support"): the path must stay one word.
        import shlex
        self.runner.claude_missing = True
        result = self.setup(mcp=True)
        detail = [x.detail for x in result.lines if x.label == "mcp"][0]
        command = detail.split("run: ", 1)[1]
        self.assertIn(" ", str(self.lay.wrapper))
        self.assertEqual(shlex.split(command)[-2:], [str(self.lay.wrapper), "mcp"])

    def test_a_failing_add_is_failed_and_the_other_steps_run(self) -> None:
        self.runner.claude_add_rc = 1
        result = self.setup(mcp=True, guard=True, skill_link=True)
        statuses = self.statuses(result)
        self.assertEqual((statuses["mcp"], statuses["hook"], statuses["skill link"]), ("failed", "ok", "ok"))
        self.assertEqual(result.code, 1)
        self.assertNotIn("mcp", self.record()["wrote"])

    def test_an_entry_with_a_foreign_command_is_kept(self) -> None:
        self.put({"type": "stdio", "command": "/usr/local/bin/other", "args": ["mcp"]})
        result = self.setup(mcp=True)
        self.assertEqual(self.statuses(result)["mcp"], "kept")
        self.assertIn("not ours", [x.text for x in result.lines if x.label == "mcp"][0])
        self.assertEqual(self.mcp_calls("add"), [])
        self.assertEqual(result.code, 0)

    def test_a_foreign_entry_names_its_command_and_the_way_to_switch(self) -> None:
        self.put({"type": "stdio", "command": "/usr/local/bin/other tool", "args": ["mcp", "--x"]})
        lines = self.setup(mcp=True).lines
        mcp = [x for x in lines if x.label == "mcp"]
        self.assertEqual([x.text for x in mcp], ["mcp: kept (not ours)"])
        note = lines[lines.index(mcp[0]) + 1]
        self.assertEqual((note.label, note.status), ("", ""))
        self.assertIn("'/usr/local/bin/other tool' mcp --x", note.text)
        self.assertIn("claude mcp remove --scope user tokentempo", note.text)
        self.assertIn("tokentempo setup --mcp", note.text)

    def test_a_foreign_entry_never_shows_its_env(self) -> None:
        self.put({"type": "stdio", "command": "/usr/local/bin/other", "args": ["mcp"], "env": {"KEY": "s3cret-value"}})
        text = " ".join(x.text for x in self.setup(mcp=True).lines)
        self.assertNotIn("s3cret-value", text)
        self.assertNotIn("KEY", text)

    def test_a_foreign_entry_without_a_command_gets_only_the_way_to_switch(self) -> None:
        for entry in ({"type": "http", "url": "https://example.invalid/mcp"}, {"command": 5, "args": ["x"]}, "odd"):
            with self.subTest(entry=entry):
                self.put(entry)
                lines = self.setup(mcp=True, dry_run=True).lines
                note = lines[[x.label for x in lines].index("mcp") + 1]
                self.assertTrue(note.text.startswith("the entry"))
                self.assertIn("claude mcp remove --scope user tokentempo", note.text)
                self.assertNotIn("example.invalid", note.text)
                self.assertNotIn("odd", note.text)

    def test_the_wrapper_with_other_arguments_is_foreign(self) -> None:
        self.put({"type": "stdio", "command": str(self.lay.wrapper), "args": ["serve"]})
        self.assertEqual(self.statuses(self.setup(mcp=True))["mcp"], "kept")

    def test_an_entry_that_is_not_an_object_is_foreign(self) -> None:
        self.put("tokentempo mcp")
        self.assertEqual(self.statuses(self.setup(mcp=True))["mcp"], "kept")

    def test_an_own_entry_in_the_home_form_is_unchanged_and_not_remembered(self) -> None:
        self.put(self.own_entry(f"$HOME/{self.lay.wrapper.relative_to(self.home)}"))
        result = self.setup(mcp=True)
        self.assertEqual(self.statuses(result)["mcp"], "unchanged")
        self.assertEqual(self.mcp_calls("add"), [])
        self.assertNotIn("mcp", self.record()["wrote"])

    def test_an_own_entry_at_another_place_is_replaced(self) -> None:
        self.put(self.own_entry("/old/home/Library/Application Support/tokentempo/bin/tokentempo"))
        result = self.setup(mcp=True)
        self.assertEqual(self.statuses(result)["mcp"], "ok")
        self.assertEqual([len(self.mcp_calls("remove")), len(self.mcp_calls("add"))], [1, 1])
        self.assertEqual(self.servers()["tokentempo"]["command"], str(self.lay.wrapper))

    def test_other_servers_in_the_file_are_never_touched(self) -> None:
        self.runner.claude_json.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "keep": 1}))
        self.setup(mcp=True)
        data = json.loads(self.runner.claude_json.read_text())
        self.assertEqual((data["keep"], data["mcpServers"]["other"]), (1, {"command": "x"}))

    def test_the_entry_is_found_under_the_config_dir(self) -> None:
        cfg = self.root / "cfg"
        cfg.mkdir()
        self.lay = installer.Layout(self.home, self.lay.data, cfg)
        self.runner.claude_json = cfg / ".claude.json"
        self.setup(mcp=True)
        self.assertEqual(self.statuses(self.setup(mcp=True, now=5000.0))["mcp"], "unchanged")
        self.assertEqual(len(self.mcp_calls("add")), 1)

    def test_dry_run_calls_no_add_and_writes_nothing(self) -> None:
        self.setup()
        before = snapshot(self.home)
        result = self.setup(mcp=True, dry_run=True)
        self.assertEqual(self.statuses(result)["mcp"], "would write")
        self.assertEqual(self.mcp_calls("add"), [])
        self.assertEqual(snapshot(self.home), before)

    def test_dry_run_without_claude_says_skipped(self) -> None:
        self.runner.claude_missing = True
        self.assertEqual(self.statuses(self.setup(mcp=True, dry_run=True))["mcp"], "skipped")

    def test_teardown_removes_our_entry_through_claude(self) -> None:
        self.setup(mcp=True)
        result = self.teardown()
        self.assertEqual(self.statuses(result)["mcp"], "ok")
        self.assertEqual(self.mcp_calls("remove"),
                         [["claude", "mcp", "remove", "--scope", "user", "tokentempo"]])
        self.assertEqual(self.servers(), {})

    def test_teardown_keeps_an_equivalent_entry_that_setup_did_not_write(self) -> None:
        self.setup()
        self.put(self.own_entry())
        result = self.teardown()
        self.assertEqual(self.statuses(result)["mcp"], "kept")
        self.assertEqual(self.mcp_calls("remove"), [])

    def test_teardown_keeps_an_entry_that_was_changed_after_setup(self) -> None:
        self.setup(mcp=True)
        self.put({"type": "stdio", "command": "/usr/local/bin/other", "args": ["mcp"]})
        result = self.teardown()
        self.assertEqual(self.statuses(result)["mcp"], "kept")
        self.assertEqual(self.mcp_calls("remove"), [])

    def test_teardown_without_an_entry_is_unchanged(self) -> None:
        self.setup()
        self.assertEqual(self.statuses(self.teardown())["mcp"], "unchanged")
        self.assertEqual(self.mcp_calls("remove"), [])

    def test_a_failing_remove_is_failed_the_other_steps_go_on_and_the_own_code_stays(self) -> None:
        self.setup(mcp=True)
        self.runner.claude_remove_rc = 1
        result = self.teardown()
        self.assertEqual(self.statuses(result)["mcp"], "failed")
        self.assertEqual(result.code, 1)
        self.assertEqual(self.statuses(result)["collector"], "ok")
        self.assertTrue(self.lay.app.exists())

    def test_teardown_without_claude_warns_with_the_command_and_code_0(self) -> None:
        self.setup(mcp=True)
        self.runner.claude_missing = True
        result = self.teardown()
        self.assertEqual(self.statuses(result)["mcp"], "warning")
        self.assertIn("claude mcp remove", [x.text for x in result.lines if x.label == "mcp"][0])
        self.assertEqual(result.code, 0)

    def test_teardown_dry_run_removes_nothing(self) -> None:
        self.setup(mcp=True)
        result = self.teardown(dry_run=True)
        self.assertEqual(self.statuses(result)["mcp"], "would remove")
        self.assertEqual(self.mcp_calls("remove"), [])


class SkillLinkSwitchTest(InstallerTestCase):
    def target(self) -> Path:
        return self.lay.app / "skills" / "tokentempo"

    def test_the_link_points_to_the_copy_in_the_data_folder(self) -> None:
        result = self.setup(skill_link=True)
        self.assertEqual(self.statuses(result)["skill link"], "ok")
        self.assertTrue(self.link().is_symlink())
        self.assertEqual(os.readlink(self.link()), str(self.target()))
        self.assertEqual((self.link() / "SKILL.md").read_text(), "skill\n")
        self.assertEqual(self.record()["wrote"]["skill_link"], str(self.target()))

    def test_the_second_run_is_unchanged_and_writes_nothing(self) -> None:
        self.setup(skill_link=True)
        before = snapshot(self.home)
        self.assertEqual(self.statuses(self.setup(skill_link=True, now=5000.0))["skill link"], "unchanged")
        self.assertEqual(snapshot(self.home), before)

    def test_without_the_switch_no_link(self) -> None:
        self.setup()
        self.assertFalse(os.path.lexists(self.link()))

    def test_a_folder_is_kept(self) -> None:
        self.link().mkdir(parents=True)
        (self.link() / "mine.txt").write_text("x")
        result = self.setup(skill_link=True)
        self.assertEqual(self.statuses(result)["skill link"], "kept")
        self.assertIn("not ours", [x.text for x in result.lines if x.label == "skill link"][0])
        self.assertTrue(self.link().is_dir() and not self.link().is_symlink())
        self.assertEqual(result.code, 0)

    def test_a_foreign_link_is_kept_even_when_it_dangles(self) -> None:
        self.link().parent.mkdir(parents=True)
        self.link().symlink_to(self.root / "somewhere-gone")
        self.assertEqual(self.statuses(self.setup(skill_link=True))["skill link"], "kept")
        self.assertEqual(os.readlink(self.link()), str(self.root / "somewhere-gone"))

    def test_a_link_into_the_clone_made_by_hand_is_not_ours(self) -> None:
        self.link().parent.mkdir(parents=True)
        self.link().symlink_to(self.origin / "skills" / "tokentempo")
        self.assertEqual(self.statuses(self.setup(skill_link=True))["skill link"], "kept")
        self.assertNotIn("skill_link", self.record()["wrote"])

    def test_a_plain_file_is_kept(self) -> None:
        self.link().parent.mkdir(parents=True)
        self.link().write_text("x")
        self.assertEqual(self.statuses(self.setup(skill_link=True))["skill link"], "kept")
        self.assertEqual(self.link().read_text(), "x")

    def test_our_link_to_an_earlier_data_folder_is_replaced(self) -> None:
        self.setup(skill_link=True)
        old = self.root / "old-data/app/skills/tokentempo"
        os.unlink(self.link())
        self.link().symlink_to(old)
        record = self.record()
        record["wrote"]["skill_link"] = str(old)
        (self.lay.data / "install.json").write_text(json.dumps(record))
        self.assertEqual(self.statuses(self.setup(skill_link=True, now=5000.0))["skill link"], "ok")
        self.assertEqual(os.readlink(self.link()), str(self.target()))

    def test_the_link_follows_the_config_dir(self) -> None:
        self.lay = installer.Layout(self.home, self.lay.data, self.root / "cfg")
        self.setup(skill_link=True)
        self.assertTrue(os.path.islink(self.root / "cfg/skills/tokentempo"))
        self.assertFalse((self.home / ".claude").exists())

    def test_dry_run_writes_nothing(self) -> None:
        self.setup()
        before = snapshot(self.home)
        self.assertEqual(self.statuses(self.setup(skill_link=True, dry_run=True))["skill link"], "would write")
        self.assertEqual(snapshot(self.home), before)

    def test_doctor_sees_the_link_as_ok_and_a_missing_copy_as_missing(self) -> None:
        from tokentempo import doctor
        from tokentempo.config import Config
        self.setup(skill_link=True)
        ctx = doctor.Context(self.home, self.lay.claude, 0.0, Config(), self.lay.settings, None)
        self.assertEqual(doctor.check_skill(ctx)["status"], "ok")
        shutil.rmtree(self.lay.app)
        self.assertEqual(doctor.check_skill(ctx)["status"], "warning")

    def test_teardown_removes_our_link(self) -> None:
        self.setup(skill_link=True)
        self.assertEqual(self.statuses(self.teardown())["skill link"], "ok")
        self.assertFalse(os.path.lexists(self.link()))

    def test_teardown_keeps_a_link_that_setup_did_not_write(self) -> None:
        self.setup()
        self.link().parent.mkdir(parents=True)
        self.link().symlink_to(self.target())
        self.assertEqual(self.statuses(self.teardown())["skill link"], "kept")
        self.assertTrue(os.path.islink(self.link()))

    def test_teardown_keeps_a_link_that_was_changed_and_a_folder(self) -> None:
        self.setup(skill_link=True)
        os.unlink(self.link())
        self.link().mkdir()
        self.assertEqual(self.statuses(self.teardown())["skill link"], "kept")
        self.assertTrue(self.link().is_dir())

    def test_teardown_without_a_link_is_unchanged(self) -> None:
        self.setup()
        self.assertEqual(self.statuses(self.teardown())["skill link"], "unchanged")

    def test_teardown_dry_run_keeps_the_link(self) -> None:
        self.setup(skill_link=True)
        self.assertEqual(self.statuses(self.teardown(dry_run=True))["skill link"], "would remove")
        self.assertTrue(os.path.islink(self.link()))


class AllSwitchesTest(InstallerTestCase):
    def test_dry_run_with_all_three_writes_nothing_and_names_the_steps(self) -> None:
        before = snapshot(self.root)
        result = self.setup(guard=True, mcp=True, skill_link=True, dry_run=True)
        self.assertEqual(snapshot(self.root), before)
        statuses = self.statuses(result)
        self.assertEqual([statuses[k] for k in ("hook", "mcp", "skill link")], ["would write"] * 3)
        self.assertEqual(self.mcp_calls("add"), [])

    def test_everything_twice_then_teardown_leaves_no_trace_of_the_switches(self) -> None:
        self.setup(guard=True, mcp=True, skill_link=True)
        result = self.setup(guard=True, mcp=True, skill_link=True, now=5000.0)
        steps = [x for x in result.lines if x.label in ("hook", "mcp", "skill link")]
        self.assertEqual([x.status for x in steps], ["unchanged"] * 3)
        self.teardown()
        self.assertNotIn("hooks", self.read_settings())
        self.assertEqual(self.servers(), {})
        self.assertFalse(os.path.lexists(self.link()))
        self.assertFalse((self.lay.data / "install.json").exists())

    def test_core_only_skips_the_switches(self) -> None:
        self.setup(core_only=True, guard=True, mcp=True, skill_link=True)
        self.assertFalse(self.mcp_calls("add"))
        self.assertFalse(os.path.lexists(self.link()))


class CollectorPlistTest(InstallerTestCase):
    """The folder reaches the collector through the install record, not through the plist."""

    def test_the_plist_carries_no_environment(self) -> None:
        log = str(self.lay.data / "logs" / "collector.log")
        expected = plistlib.dumps({
            "Label": LABEL, "ProgramArguments": [str(self.lay.wrapper), "collect"], "StartInterval": 900,
            "RunAtLoad": True, "ProcessType": "Background", "LowPriorityIO": True,
            "StandardOutPath": log, "StandardErrorPath": log})
        for value in (None, "", str(self.root / "cc")):
            with self.subTest(value=value):
                if value is not None:
                    os.environ["CLAUDE_CONFIG_DIR"] = value
                self.assertEqual(installer.plist_bytes(self.lay), expected)


class RememberedFolderTest(InstallerTestCase):
    def setUp(self) -> None:
        super().setUp()
        os.environ["HOME"] = str(self.home)
        os.environ.pop("TOKENTEMPO_HOME", None)
        self.cc = self.root / "cc"

    def with_variable(self, folder: object, **kw) -> installer.Result:
        os.environ["CLAUDE_CONFIG_DIR"] = str(folder)
        try:
            self.lay = installer.setup_layout(self.home)
            return self.setup(**kw)
        finally:
            del os.environ["CLAUDE_CONFIG_DIR"]

    def without_variable(self, **kw) -> installer.Result:
        self.lay = installer.setup_layout(self.home)
        return self.setup(**kw)

    def test_setup_remembers_the_variable_as_an_absolute_path(self) -> None:
        for value, expected in (("~/cc", self.home / "cc"), ("cc", Path.cwd() / "cc"), (self.cc, self.cc)):
            with self.subTest(value=value):
                with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(value)}):
                    self.lay = installer.setup_layout(self.home)
                    self.setup(core_only=True)
                self.assertEqual(self.record()["claude_config_dir"], str(expected))
                self.assertNotIn("CLAUDE_CONFIG_DIR", self.lay.wrapper.read_text())

    def test_without_the_variable_the_folder_stays(self) -> None:
        self.with_variable(self.cc, guard=True)
        for switches in ({}, {"core_only": True}, {"guard": True, "mcp": True, "skill_link": True}):
            with self.subTest(switches=switches):
                self.without_variable(**switches)
                self.assertEqual(self.record()["claude_config_dir"], str(self.cc))

    def test_without_the_variable_the_entries_go_into_the_remembered_folder(self) -> None:
        self.with_variable(self.cc, core_only=True)
        self.without_variable(guard=True, skill_link=True)
        self.assertIn("statusLine", json.loads((self.cc / "settings.json").read_text()))
        self.assertTrue((self.cc / "skills" / "tokentempo").is_symlink())
        self.assertFalse((self.home / ".claude" / "settings.json").exists())

    def test_the_variable_changes_the_folder(self) -> None:
        self.with_variable(self.cc)
        self.with_variable(self.home / ".claude")
        self.assertEqual(self.record()["claude_config_dir"], str(self.home / ".claude"))
        self.assertEqual(installer.layout(self.home).claude, self.home / ".claude")

    def test_teardown_follows_the_remembered_folder(self) -> None:
        self.with_variable(self.cc)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.root / "other")
        self.lay = installer.layout(self.home)
        self.assertEqual(self.lay.claude, self.cc)
        self.teardown()
        self.assertNotIn("statusLine", json.loads((self.cc / "settings.json").read_text()))

    def test_claude_is_told_the_folder_the_entry_belongs_to(self) -> None:
        self.with_variable(self.cc, core_only=True)
        seen, claude = self.claude_by_variable()
        self.without_variable(mcp=True, runner=claude)
        self.lay = installer.layout(self.home)
        self.teardown(runner=claude)
        self.assertEqual({folder for verb, folder in seen if verb in ("add", "remove")}, {str(self.cc)})
        self.assertEqual([verb for verb, _ in seen if verb in ("add", "remove")], ["add", "remove"])
        self.assertNotIn("CLAUDE_CONFIG_DIR", os.environ)

    def watched(self) -> "tuple[list, object]":
        """The calls of ``claude mcp`` with the variable each of them saw."""
        seen: list = []
        runner = self.runner

        def watching(cmd, timeout: float = 30.0):
            if cmd[:2] == ["claude", "mcp"]:
                seen.append((cmd[2], os.environ.get("CLAUDE_CONFIG_DIR")))
            return runner(cmd, timeout)

        return seen, watching

    def test_claude_gets_no_variable_for_the_default_folder(self) -> None:
        default = self.home / ".claude"
        seen, watching = self.watched()
        self.with_variable(default, mcp=True, runner=watching)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(default)}):
            self.lay = installer.layout(self.home)
            self.teardown(runner=watching)
            self.assertEqual(os.environ["CLAUDE_CONFIG_DIR"], str(default))
        self.assertEqual([entry for entry in seen if entry[0] in ("add", "remove")], [("add", None), ("remove", None)])

    def hints(self, folder: Path) -> "list[str]":
        """What ``setup`` and ``teardown`` say to run by hand while ``claude`` is not found."""
        runner = self.runner

        def missing(cmd, timeout: float = 30.0):
            return (127, "") if cmd[0] == "claude" else runner(cmd, timeout)

        added = self.with_variable(folder, mcp=True, runner=missing)
        runner.claude_json = (folder if folder != self.home / ".claude" else self.home) / ".claude.json"
        runner.claude_json.parent.mkdir(parents=True, exist_ok=True)
        runner.claude_json.write_text(json.dumps({"mcpServers": {"tokentempo": {
            "command": str(self.lay.wrapper), "args": ["mcp"]}}}))
        record = self.record()
        record["wrote"]["mcp"] = True
        (self.lay.data / "install.json").write_text(json.dumps(record))
        self.lay = installer.layout(self.home)
        removed = self.teardown(runner=missing)
        return [line.detail.split("run: ", 1)[1] for result in (added, removed) for line in result.lines
                if line.label == "mcp"]

    def test_the_commands_to_run_by_hand_name_another_folder(self) -> None:
        folder = self.root / "it's here"
        found = self.hints(folder)
        self.assertEqual(len(found), 2)
        for hint, verb in zip(found, ("add", "remove")):
            self.assertEqual(shlex.split(hint)[:4], [f"CLAUDE_CONFIG_DIR={folder}", "claude", "mcp", verb])

    def test_the_commands_to_run_by_hand_name_no_folder_for_the_default(self) -> None:
        found = self.hints(self.home / ".claude")
        self.assertEqual(len(found), 2)
        for hint in found:
            self.assertTrue(hint.startswith("claude mcp "), hint)

    def test_the_command_against_a_foreign_entry_names_the_folder_too(self) -> None:
        for folder, prefix in ((self.cc, f"CLAUDE_CONFIG_DIR={self.cc} "), (self.home / ".claude", "")):
            with self.subTest(folder=folder):
                lay = ownership.Layout(self.home, self.lay.data, folder)
                with mock.patch.object(claude_config, "_mcp_entry", return_value={"command": "/elsewhere/tt"}):
                    lines, _ = claude_config.step_mcp(lay, False, lambda command: (0, ""))
                self.assertIn(f"instead run: {prefix}claude mcp remove --scope user tokentempo, then", lines[1].text)

    def sessions_use_the_variable(self) -> Path:
        """The default folder with the ``.claude.json`` Claude Code only creates there while the variable is set."""
        default = self.home / ".claude"
        default.mkdir(exist_ok=True)
        (default / ".claude.json").write_text("{}")
        self.runner.claude_json = default / ".claude.json"
        return default

    def test_claude_gets_the_variable_where_the_sessions_use_it_for_the_default_folder(self) -> None:
        default = self.sessions_use_the_variable()
        for value in (str(default), f"{default}/", "~/.claude"):
            with self.subTest(value=value):
                self.runner.calls.clear()
                seen, watching = self.watched()
                self.with_variable(value, mcp=True, runner=watching)
                self.assertIn("tokentempo", self.servers())
                again = self.with_variable(value, mcp=True, runner=watching)
                self.assertEqual(self.statuses(again)["mcp"], "unchanged")
                with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": value}):
                    self.lay = installer.layout(self.home)
                    self.assertEqual(self.statuses(self.teardown(runner=watching))["mcp"], "ok")
                    self.assertEqual(os.environ["CLAUDE_CONFIG_DIR"], value)
                self.assertEqual([entry for entry in seen if entry[0] in ("add", "remove")],
                                 [("add", str(default)), ("remove", str(default))])

    def test_a_linked_default_folder_counts_the_same(self) -> None:
        (self.root / "dotfiles").mkdir()
        (self.home / ".claude").symlink_to(self.root / "dotfiles")
        default = self.sessions_use_the_variable()
        seen, watching = self.watched()
        self.with_variable(default, mcp=True, runner=watching)
        self.assertEqual([entry for entry in seen if entry[0] == "add"], [("add", str(default))])

    def test_without_the_variable_the_file_in_the_default_folder_changes_nothing(self) -> None:
        default = self.sessions_use_the_variable()
        (default / ".claude.json").write_text(
            json.dumps({"mcpServers": {"tokentempo": {"command": "/elsewhere/tt"}}}))
        self.runner.claude_json = self.home / ".claude.json"
        seen, watching = self.watched()
        added = self.without_variable(mcp=True, runner=watching)
        self.assertEqual(self.statuses(added)["mcp"], "ok")
        self.assertEqual(self.statuses(self.without_variable(mcp=True, runner=watching))["mcp"], "unchanged")
        self.teardown(runner=watching)
        self.assertEqual([entry for entry in seen if entry[0] in ("add", "remove")], [("add", None), ("remove", None)])

    def test_the_commands_to_run_by_hand_name_the_default_folder_the_sessions_use(self) -> None:
        default = self.sessions_use_the_variable()

        def missing(cmd, timeout: float = 30.0):
            return (127, "") if cmd[0] == "claude" else self.runner(cmd, timeout)

        added = self.with_variable(default, mcp=True, runner=missing)
        self.runner.claude_json.write_text(json.dumps({"mcpServers": {"tokentempo": {
            "command": str(self.lay.wrapper), "args": ["mcp"]}}}))
        record = self.record()
        record["wrote"]["mcp"] = True
        (self.lay.data / "install.json").write_text(json.dumps(record))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(default)}):
            self.lay = installer.layout(self.home)
            removed = self.teardown(runner=missing)
        hints = [line.detail.split("run: ", 1)[1] for result in (added, removed) for line in result.lines
                 if line.label == "mcp"]
        self.assertEqual([shlex.split(hint)[:4] for hint in hints],
                         [[f"CLAUDE_CONFIG_DIR={default}", "claude", "mcp", verb] for verb in ("add", "remove")])

    def claude_by_variable(self) -> "tuple[list, object]":
        """A fake that picks its file by the variable and refuses to remove what is not in it, as ``claude`` does."""
        seen: list = []

        def run(cmd, timeout: float = 30.0):
            if cmd[:2] != ["claude", "mcp"]:
                return self.runner(cmd, timeout)
            folder = os.environ.get("CLAUDE_CONFIG_DIR")
            seen.append((cmd[2], folder))
            self.runner.claude_json = Path(folder or self.home) / ".claude.json"
            if cmd[2] == "remove" and "tokentempo" not in self.servers():
                return 1, ""
            return self.runner(cmd, timeout)

        return seen, run

    def entry_in(self, folder: Path) -> "object":
        try:
            return json.loads((folder / ".claude.json").read_text())["mcpServers"].get("tokentempo")
        except (OSError, KeyError):
            return None

    def register(self, folder: Path, command: object) -> None:
        folder.mkdir(exist_ok=True)
        (folder / ".claude.json").write_text(
            json.dumps({"mcpServers": {"tokentempo": {"command": str(command), "args": ["mcp"]}}}))

    def folders_with_the_variable(self):
        """Another folder and the default one the sessions use with the variable, each in a fresh case."""
        for name in ("another folder", "default folder"):
            with self.subTest(name):
                for folder in (self.home, self.cc):
                    (folder / ".claude.json").unlink(missing_ok=True)
                yield self.cc if name == "another folder" else self.sessions_use_the_variable()

    def installed_in_both(self, folder: Path, claude: object) -> None:
        """``setup --mcp`` first without the variable, then with it."""
        self.without_variable_recorded(mcp=True, runner=claude)
        self.with_variable(folder, mcp=True, runner=claude)

    def without_variable_recorded(self, **kw) -> installer.Result:
        """A run without the variable and without a folder noted by an earlier one."""
        self.lay = ownership.Layout(self.home, self.lay.data, self.home / ".claude")
        (self.lay.data / "install.json").unlink(missing_ok=True)
        return self.setup(**kw)

    def test_setup_registers_where_the_sessions_look_although_the_home_has_the_entry(self) -> None:
        for folder in self.folders_with_the_variable():
            seen, claude = self.claude_by_variable()
            self.without_variable_recorded(mcp=True, runner=claude)
            added = self.with_variable(folder, mcp=True, runner=claude)
            self.assertEqual(self.statuses(added)["mcp"], "ok")
            self.assertEqual(seen, [("add", None), ("add", str(folder))])
            self.assertEqual(self.entry_in(folder), self.entry_in(self.home))

    def test_teardown_removes_our_entry_from_both_files(self) -> None:
        for folder in self.folders_with_the_variable():
            seen, claude = self.claude_by_variable()
            self.installed_in_both(folder, claude)
            seen.clear()
            self.lay = installer.layout(self.home)
            result = self.teardown(runner=claude)
            self.assertEqual((result.code, self.statuses(result)["mcp"]), (0, "ok"))
            self.assertEqual(seen, [("remove", None), ("remove", str(folder))])
            self.assertEqual((self.entry_in(self.home), self.entry_in(folder)), (None, None))

    def test_teardown_leaves_a_foreign_entry_in_either_file(self) -> None:
        for foreign_at_home in (True, False):
            for folder in self.folders_with_the_variable():
                seen, claude = self.claude_by_variable()
                self.installed_in_both(folder, claude)
                seen.clear()
                foreign, ours = (self.home, folder) if foreign_at_home else (folder, self.home)
                self.register(foreign, "/elsewhere/tt")
                self.lay = installer.layout(self.home)
                result = self.teardown(runner=claude)
                self.assertEqual((result.code, self.statuses(result)["mcp"]), (0, "ok"))
                self.assertEqual(len(seen), 1)
                self.assertIsNone(self.entry_in(ours))
                self.assertEqual(self.entry_in(foreign)["command"], "/elsewhere/tt")

    def test_one_failing_removal_is_failed_and_the_next_run_finishes(self) -> None:
        for failing in (None, str(self.cc)):
            with self.subTest(failing=failing):
                seen, claude = self.claude_by_variable()
                self.installed_in_both(self.cc, claude)

                def refusing(cmd, timeout: float = 30.0):
                    if cmd[:3] == ["claude", "mcp", "remove"] and os.environ.get("CLAUDE_CONFIG_DIR") == failing:
                        return 1, ""
                    return claude(cmd, timeout)

                self.lay = installer.layout(self.home)
                first = self.teardown(runner=refusing)
                self.assertEqual((first.code, self.statuses(first)["mcp"]), (1, "failed"))
                left = [folder for folder in (self.home, self.cc) if self.entry_in(folder)]
                self.assertEqual(left, [self.home if failing is None else self.cc])
                second = self.teardown(runner=claude)
                self.assertEqual((second.code, self.statuses(second)["mcp"]), (0, "ok"))

    def test_the_commands_to_run_by_hand_name_both_removals(self) -> None:
        for folder in self.folders_with_the_variable():
            _, claude = self.claude_by_variable()
            self.installed_in_both(folder, claude)

            def missing(cmd, timeout: float = 30.0):
                return (127, "") if cmd[0] == "claude" else self.runner(cmd, timeout)

            self.lay = installer.layout(self.home)
            result = self.teardown(runner=missing)
            self.assertEqual((result.code, self.statuses(result)["mcp"]), (0, "warning"))
            detail = [line.detail for line in result.lines if line.label == "mcp"][0]
            remove = "claude mcp remove --scope user tokentempo"
            self.assertEqual(detail.split("run: ", 1)[1].split("; "),
                             [f"env -u CLAUDE_CONFIG_DIR {remove}", f"CLAUDE_CONFIG_DIR={folder} {remove}"])

    def test_two_names_of_one_file_are_removed_once(self) -> None:
        _, claude = self.claude_by_variable()
        self.without_variable_recorded(mcp=True, runner=claude)
        self.cc.mkdir()
        (self.cc / ".claude.json").symlink_to(self.home / ".claude.json")
        seen, claude = self.claude_by_variable()
        self.lay = ownership.Layout(self.home, self.lay.data, self.cc)
        result = self.teardown(runner=claude)
        self.assertEqual((result.code, self.statuses(result)["mcp"]), (0, "ok"))
        self.assertEqual(seen, [("remove", None)])

    def cache(self) -> Path:
        path = self.lay.data / "costs-cache.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        return path

    def test_a_changed_folder_drops_the_cost_cache(self) -> None:
        self.without_variable()
        cache = self.cache()
        self.without_variable()
        self.assertTrue(cache.exists())
        self.with_variable(self.cc, dry_run=True)
        self.assertTrue(cache.exists())
        self.with_variable(self.cc, core_only=True)
        self.assertFalse(cache.exists())
        cache = self.cache()
        self.with_variable(self.cc)
        self.without_variable()
        self.assertTrue(cache.exists())
        self.with_variable(self.root / "two")
        self.assertFalse(cache.exists())


class ForeignCollectorTest(InstallerTestCase):
    """A job under the collector's label that another installation loaded is left alone."""

    FOREIGN = "/home/other/Library/LaunchAgents/io.github.muellerei.tokentempo.collector.plist"

    def foreign(self, path: str = FOREIGN) -> None:
        self.runner.loaded = True
        self.runner.loaded_path = path

    def collector(self, result: installer.Result) -> installer.Line:
        return [x for x in result.lines if x.label == "collector"][0]

    def test_setup_keeps_a_foreign_job_with_the_path_and_a_hint(self) -> None:
        self.foreign()
        result = self.setup()
        line = self.collector(result)
        self.assertEqual((line.status, line.detail, result.code), ("kept", "not ours", 0))
        text = "\n".join(x.text for x in result.lines)
        self.assertIn(self.FOREIGN, text)
        self.assertIn("--replace-collector", text)
        self.assertEqual(self.runner.writes(), [])

    def test_setup_writes_its_own_plist_next_to_a_foreign_job(self) -> None:
        self.foreign()
        self.setup()
        self.assertTrue(self.lay.plist.is_file())
        self.assertEqual(self.lay.plist.read_bytes(), installer.plist_bytes(self.lay))

    def test_a_foreign_path_with_spaces_is_kept_whole(self) -> None:
        path = "/home/other user/Library/LaunchAgents/x y.plist"
        self.foreign(path)
        result = self.setup()
        self.assertEqual(self.collector(result).status, "kept")
        self.assertIn(path, "\n".join(x.text for x in result.lines))
        self.assertEqual(self.runner.writes(), [])

    def test_replace_collector_replaces_a_foreign_job(self) -> None:
        self.foreign()
        result = self.setup(replace_collector=True)
        self.assertEqual(self.collector(result).status, "ok")
        self.assertEqual([c[1] for c in self.runner.writes()], ["bootout", "bootstrap"])
        self.assertEqual(self.runner.loaded_path, str(self.lay.plist))

    def test_replace_collector_with_an_own_job_is_unchanged(self) -> None:
        self.setup()
        calls = len(self.runner.calls)
        result = self.setup(replace_collector=True)
        self.assertEqual(self.collector(result).status, "unchanged")
        self.assertEqual([c for c in self.runner.calls[calls:] if c[1:2] in (["bootout"], ["bootstrap"])], [])

    def test_an_own_job_is_unchanged_on_the_second_run(self) -> None:
        self.setup()
        self.assertEqual(self.runner.loaded_path, str(self.lay.plist))
        self.assertEqual(self.collector(self.setup()).status, "unchanged")

    def test_an_own_job_with_a_changed_plist_is_reloaded(self) -> None:
        self.setup()
        self.lay.plist.write_bytes(b"old")
        result = self.setup()
        self.assertEqual(self.collector(result).status, "ok")
        self.assertEqual([c[1] for c in self.runner.writes()][-2:], ["bootout", "bootstrap"])

    def test_the_own_path_is_compared_after_resolving_links(self) -> None:
        self.setup()
        link = self.root / "link"
        link.symlink_to(self.lay.plist.parent)
        self.runner.loaded_path = str(link / self.lay.plist.name)
        self.assertEqual(self.collector(self.setup()).status, "unchanged")

    def test_no_job_loaded_is_bootstrapped(self) -> None:
        result = self.setup()
        self.assertEqual(self.collector(result).status, "ok")
        self.assertEqual([c[1] for c in self.runner.writes()], ["bootstrap"])

    def test_a_job_without_a_path_line_counts_as_our_own(self) -> None:
        self.runner.loaded = True
        result = self.setup()
        self.assertEqual(self.collector(result).status, "ok")
        self.assertEqual([c[1] for c in self.runner.writes()], ["bootout", "bootstrap"])

    def other_installation(self) -> bytes:
        """Another data folder under the same HOME: same plist path, another program."""
        other = self.root / "elsewhere/bin/tokentempo"
        foreign = plistlib.dumps({"Label": LABEL, "ProgramArguments": [str(other), "collect"]})
        self.lay.plist.parent.mkdir(parents=True)
        self.lay.plist.write_bytes(foreign)
        self.runner.loaded = True
        self.runner.loaded_path = str(self.lay.plist)
        self.runner.loaded_program = str(other)
        return foreign

    def test_a_job_with_our_plist_path_but_another_program_is_kept_and_its_plist_stays(self) -> None:
        foreign = self.other_installation()
        result = self.setup()
        line = self.collector(result)
        self.assertEqual((line.status, line.detail, result.code), ("kept", "not ours", 0))
        self.assertIn(str(self.root / "elsewhere/bin/tokentempo"), "\n".join(x.text for x in result.lines))
        self.assertEqual(self.runner.writes(), [])
        self.assertEqual(self.lay.plist.read_bytes(), foreign)

    def test_replace_collector_takes_over_a_job_with_another_program(self) -> None:
        self.other_installation()
        result = self.setup(replace_collector=True)
        self.assertEqual(self.collector(result).status, "ok")
        self.assertEqual([c[1] for c in self.runner.writes()], ["bootout", "bootstrap"])
        self.assertEqual(self.runner.loaded_program, str(self.lay.wrapper))
        self.assertEqual(self.lay.plist.read_bytes(), installer.plist_bytes(self.lay))

    def test_teardown_leaves_a_job_with_another_program_and_its_plist_alone(self) -> None:
        foreign = self.other_installation()
        result = self.teardown()
        self.assertEqual(self.collector(result).status, "kept")
        self.assertEqual(self.runner.writes(), [])
        self.assertEqual(self.lay.plist.read_bytes(), foreign)

    def test_a_job_with_our_path_and_our_program_is_ours(self) -> None:
        self.runner.loaded = True
        self.runner.loaded_path = str(self.lay.plist)
        self.runner.loaded_program = str(self.lay.wrapper)
        self.lay.plist.parent.mkdir(parents=True)
        self.lay.plist.write_bytes(installer.plist_bytes(self.lay))
        self.assertEqual(self.collector(self.setup()).status, "unchanged")

    def test_dry_run_with_a_foreign_job_says_kept_and_writes_nothing(self) -> None:
        self.foreign()
        self.lay.data.mkdir(parents=True)
        before = snapshot(self.home)
        result = self.setup(dry_run=True)
        self.assertEqual(self.collector(result).status, "kept")
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual(self.runner.writes(), [])

    def test_dry_run_with_replace_collector_plans_the_replacement(self) -> None:
        self.foreign()
        result = self.setup(dry_run=True, replace_collector=True)
        self.assertEqual(self.collector(result).status, "would replace")
        self.assertEqual(self.runner.writes(), [])

    def test_teardown_leaves_a_foreign_job_loaded_and_removes_the_own_plist(self) -> None:
        self.setup()
        self.foreign()
        result = self.teardown()
        line = self.collector(result)
        self.assertEqual((line.status, line.detail, result.code), ("kept", "not ours", 0))
        self.assertIn(self.FOREIGN, "\n".join(x.text for x in result.lines))
        self.assertFalse(self.lay.plist.exists())
        self.assertEqual([c for c in self.runner.writes() if c[1] == "bootout"], [])
        self.assertTrue(self.runner.loaded)

    def test_teardown_with_a_foreign_job_and_no_own_plist_touches_nothing(self) -> None:
        self.foreign()
        result = self.teardown()
        self.assertEqual(self.collector(result).status, "kept")
        self.assertEqual(self.runner.writes(), [])

    def test_teardown_dry_run_with_a_foreign_job_removes_nothing(self) -> None:
        self.setup()
        self.foreign()
        before = snapshot(self.home)
        result = self.teardown(dry_run=True)
        self.assertEqual(self.collector(result).status, "kept")
        self.assertEqual(snapshot(self.home), before)

    def test_teardown_still_unloads_an_own_job(self) -> None:
        self.setup()
        result = self.teardown()
        self.assertEqual(self.collector(result).status, "ok")
        self.assertFalse(self.runner.loaded)
        self.assertFalse(self.lay.plist.exists())
