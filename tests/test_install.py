"""install.sh in an isolated HOME; launchctl is a shim, so nothing outside the temp HOME is touched."""
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "install.sh"
UNINSTALL = Path(__file__).resolve().parent.parent / "uninstall.sh"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tokentempo import installer  # noqa: E402


class PythonCandidatesTest(unittest.TestCase):
    """The scripts keep their own copy of the interpreter list (they run before any Python is known)."""

    def test_the_scripts_try_the_same_pythons_in_the_same_order_as_the_installer(self) -> None:
        for script in (SCRIPT, UNINSTALL):
            found = re.search(r"TOKENTEMPO_PYTHON_CANDIDATES:-([^}]+)\}", script.read_text())
            self.assertIsNotNone(found, script.name)
            self.assertEqual(tuple(found.group(1).split()), installer.PYTHON_CANDIDATES, script.name)


class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.home.mkdir()
        shims = root / "bin"
        shims.mkdir()
        self.launchctl_log = root / "launchctl.log"
        shim = shims / "launchctl"
        shim.write_text(f'#!/bin/sh\necho "$@" >> "{self.launchctl_log}"\nexit 0\n')
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        self.env = {"HOME": str(self.home), "PATH": f"{shims}:/usr/bin:/bin"}

    def install(self) -> None:
        subprocess.run(["/bin/bash", str(SCRIPT), "--no-statusline"],
                       env=self.env, capture_output=True, text=True, check=True)

    def test_collector_runs_through_the_wrapper(self) -> None:
        # macOS lists a background item under the file name of its program; a bare interpreter showed as "python3".
        self.install()
        wrapper = self.home / "Library/Application Support/tokentempo/bin/tokentempo"
        with open(self.home / "Library/LaunchAgents/io.github.muellerei.tokentempo.collector.plist", "rb") as f:
            plist = plistlib.load(f)
        self.assertEqual(plist["ProgramArguments"], [str(wrapper), "collect"])
        self.assertTrue(wrapper.is_file() and os.access(wrapper, os.X_OK))
        self.assertEqual(plist["Label"], "io.github.muellerei.tokentempo.collector")
        self.assertEqual(plist["StartInterval"], 900)

    def test_the_removed_menu_bar_plugin_option_is_unknown(self) -> None:
        result = subprocess.run(["/bin/bash", str(SCRIPT), "--no-swiftbar"],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Unknown option", result.stdout + result.stderr)
        self.assertFalse((self.home / "Library").exists())

    def test_the_three_switches_reach_setup_with_a_fake_claude(self) -> None:
        claude_log = self.home.parent / "claude.log"
        shim = self.env_shim("claude")
        shim.write_text(f'#!/bin/sh\necho "$@" >> "{claude_log}"\nexit 0\n')
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        result = subprocess.run(["/bin/bash", str(SCRIPT), "--no-statusline", "--guard", "--mcp", "--skill-link"],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        wrapper = self.home / "Library/Application Support/tokentempo/bin/tokentempo"
        self.assertIn(f"mcp add --scope user tokentempo -- {wrapper} mcp", claude_log.read_text())
        self.assertIn(" guard ", (self.home / ".claude/settings.json").read_text())
        self.assertTrue((self.home / ".claude/skills/tokentempo").is_symlink())

    def foreign_launchctl(self) -> None:
        shim = Path(self.env["PATH"].split(":")[0]) / "launchctl"
        shim.write_text(f'#!/bin/sh\necho "$@" >> "{self.launchctl_log}"\n'
                        '[ "$1" = print ] && printf "x = {\\n\\tpath = /elsewhere/other.plist\\n}\\n"\nexit 0\n')

    def run_install(self, *args: str) -> "subprocess.CompletedProcess[str]":
        return subprocess.run(["/bin/bash", str(SCRIPT), "--no-statusline", *args],
                              env=self.env, capture_output=True, text=True)

    def test_a_foreign_collector_is_left_alone_by_default(self) -> None:
        self.foreign_launchctl()
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kept (not ours)", result.stdout)
        log = self.launchctl_log.read_text()
        self.assertNotIn("bootstrap", log)
        self.assertNotIn("bootout", log)

    def test_replace_collector_reaches_setup(self) -> None:
        self.foreign_launchctl()
        result = self.run_install("--replace-collector")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.launchctl_log.read_text()
        self.assertIn("bootout", log)
        self.assertIn("bootstrap", log)

    def test_the_help_names_the_three_switches(self) -> None:
        result = subprocess.run(["/bin/bash", str(SCRIPT), "--help"], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        for switch in ("--guard", "--mcp", "--skill-link", "--replace-collector"):
            self.assertIn(switch, result.stdout)

    def test_a_failing_launchctl_bootstrap_warns_and_still_ends_with_0(self) -> None:
        (self.env_shim("launchctl")).write_text('#!/bin/sh\n[ "$1" = bootstrap ] && exit 5\nexit 0\n')
        result = subprocess.run(["/bin/bash", str(SCRIPT), "--no-statusline"], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("could not schedule the collector", result.stderr)

    def env_shim(self, name: str) -> Path:
        return Path(self.env["PATH"].split(":")[0]) / name

    def test_dry_run_writes_nothing(self) -> None:
        env = {**self.env, "PYTHONDONTWRITEBYTECODE": "1"}  # Apple's Python caches below ~/Library
        result = subprocess.run(["/bin/bash", str(SCRIPT), "--dry-run"], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.home.rglob("*")), [])
        self.assertIn("would write", result.stdout)

    def test_a_second_run_changes_nothing_and_does_not_reload_the_collector(self) -> None:
        self.install()
        before = self.launchctl_log.read_text()
        self.install()
        added = self.launchctl_log.read_text()[len(before):]
        self.assertNotIn("bootstrap", added)
        self.assertNotIn("bootout", added)

    def core_only(self) -> subprocess.CompletedProcess:
        return subprocess.run(["/bin/bash", str(SCRIPT), "--core-only"],
                              env=self.env, capture_output=True, text=True, check=True)

    def test_core_only_copies_the_core_and_touches_nothing_else(self) -> None:
        data = self.home / "Library/Application Support/tokentempo"
        data.mkdir(parents=True)
        (data / "config.json").write_text('{"language": "de"}')
        (data / "state.db").write_text("history")
        (data / "app").mkdir()
        (data / "app" / "stale.py").write_text("old")
        self.core_only()
        self.assertEqual((data / "config.json").read_text(), '{"language": "de"}')
        self.assertEqual((data / "state.db").read_text(), "history")
        self.assertTrue((data / "app/src/cli.py").is_file())
        self.assertTrue(os.access(data / "bin/tokentempo", os.X_OK))
        self.assertFalse((self.home / "Library/LaunchAgents").exists(), "no collector in core-only mode")
        self.assertFalse(self.launchctl_log.exists())
        self.assertFalse((self.home / ".claude").exists(), "no settings change in core-only mode")

    def test_the_copied_core_names_its_language(self) -> None:
        self.core_only()
        wrapper = self.home / "Library/Application Support/tokentempo/bin/tokentempo"
        # `auto` reads the preference file of the home before LC_ALL/LANG, so a runner with an English
        # system would answer "en"; the file in the test home pins the system language.
        preferences = self.home / "Library/Preferences/.GlobalPreferences.plist"
        preferences.parent.mkdir(parents=True, exist_ok=True)
        with open(preferences, "wb") as handle:
            plistlib.dump({"AppleLanguages": ["fr-FR", "de-DE"]}, handle)
        out = subprocess.run([str(wrapper), "json"], env=self.env,
                             capture_output=True, text=True, check=True).stdout
        import json
        data = json.loads(out)
        self.assertEqual((data["language"], data["language_setting"]), ("de", "auto"))

    def test_the_app_build_refreshes_an_installed_core(self) -> None:
        build = (SCRIPT.parent / "app" / "build.sh").read_text()
        self.assertIn("install.sh\" --core-only", build)
        self.assertIn('-x "$core"', build, "a Mac without the core must not get a half install")



class AppBuildSwapTest(unittest.TestCase):
    def test_app_update_and_recovery(self) -> None:
        for mode in ("success", "failed_move", "interrupted", "restored_concurrently"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                script = root / "app/build.sh"
                app_name = installer.Layout.bundle_name
                bundle = script.parent / "src-tauri/target/release/bundle/macos" / app_name
                installed = root / "home/Applications" / app_name
                bundle.mkdir(parents=True)
                installed.mkdir(parents=True)
                shutil.copyfile(SCRIPT.parent / "app/build.sh", script)
                (bundle / "version").write_text("new")
                (installed / "version").write_text("old")

                shims = root / "bin"
                shims.mkdir()
                commands = {
                    "cargo": "exit 0",
                    "pgrep": "exit 1",
                    "ditto": 'exec /bin/cp -R "$@"',
                    "mv": 'case "$SWAP_TEST_MODE:$1" in\n'
                          'failed_move:*/*.app.new-*/*.app) exit 1 ;;\n'
                          'interrupted:*/*.app.new-*/*.app) kill -KILL "$PPID"; exit 1 ;;\n'
                          'restored_concurrently:*/*.app.new-*/*.app)\n'
                          '    dest_dir="$HOME/Applications"\n'
                          '    bundle_name="${1##*/}"\n'
                          '    /bin/mv "$dest_dir/$bundle_name".old-* "$dest_dir/$bundle_name" || exit 2 ;;\n'
                          'esac\n'
                          'exec /bin/mv "$@"',
                }
                for name, body in commands.items():
                    shim = shims / name
                    shim.write_text(f"#!/bin/sh\n{body}\n")
                    shim.chmod(0o755)
                env = {**os.environ, "HOME": str(root / "home"), "PATH": f"{shims}:/usr/bin:/bin",
                       "SWAP_TEST_MODE": mode}
                result = subprocess.run(["/bin/bash", str(script)], env=env, capture_output=True, text=True)
                if mode == "interrupted":
                    self.assertLess(result.returncode, 0)
                    self.assertFalse(installed.exists())
                    self.assertEqual(installer.clean_interrupted(installed), "restored")
                else:
                    self.assertEqual(result.returncode, int(mode in ("failed_move", "restored_concurrently")),
                                     result.stderr)
                self.assertEqual((installed / "version").read_text(), "new" if mode == "success" else "old")
                self.assertFalse((installed / app_name).exists())
                if mode == "restored_concurrently":
                    self.assertNotIn("could not restore the previous app", result.stderr)
                self.assertFalse(installer.has_leftovers(installed))


def trust_fixture(case: unittest.TestCase, root: Path):
    """Fake Python candidates and a ``stat`` shim: a path (or link target) with ``foreign`` in it belongs to uid 4242."""
    shims = root / "bin"
    shims.mkdir(exist_ok=True)
    stat_shim = shims / "stat"
    stat_shim.write_text('#!/bin/sh\np="$4"; t="$(readlink "$p" 2>/dev/null || echo "$p")"\n'
                         'case "$t" in *foreign*) echo 4242 ;; *) exec /usr/bin/stat "$@" ;; esac\n')
    stat_shim.chmod(0o755)

    def python(name: str) -> Path:
        path = root / name / "python3"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{root}/ran.log"\nexit 0\n')
        path.chmod(0o755)
        return path

    return shims, python


class PythonCandidateOwnerTest(unittest.TestCase):
    """A Python that belongs to another account is never run (only root and the user count)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.shims, self.python = trust_fixture(self, self.root)

    def run_script(self, *candidates: Path) -> subprocess.CompletedProcess:
        env = {"HOME": str(self.home), "PATH": f"{self.shims}:/usr/bin:/bin",
               "TOKENTEMPO_PYTHON_CANDIDATES": " ".join(str(c) for c in candidates)}
        return subprocess.run(["/bin/bash", str(SCRIPT), "--no-statusline"], env=env, capture_output=True, text=True)

    def ran(self) -> str:
        log = self.root / "ran.log"
        return log.read_text() if log.exists() else ""

    def test_a_candidate_of_another_account_is_skipped_for_the_next_one(self) -> None:
        foreign, own = self.python("foreign"), self.python("own")
        result = self.run_script(foreign, own)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("foreign", self.ran())
        self.assertIn("own ", self.ran())

    def test_only_foreign_candidates_end_with_the_not_found_message(self) -> None:
        result = self.run_script(self.python("foreign"), self.root / "missing/python3")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Python 3.9+ not found", result.stderr)
        self.assertEqual(self.ran(), "")

    def test_a_link_to_an_own_file_counts_as_own(self) -> None:
        own = self.python("own")
        link = self.root / "link" / "python3"
        link.parent.mkdir()
        link.symlink_to(own)
        self.assertEqual(self.run_script(link).returncode, 0)
        self.assertIn("own ", self.ran())

    def test_a_link_to_a_file_of_another_account_does_not(self) -> None:
        link = self.root / "link" / "python3"
        link.parent.mkdir()
        link.symlink_to(self.python("foreign"))
        result = self.run_script(link)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.ran(), "")

    def test_a_candidate_in_a_folder_writable_for_everybody_is_skipped(self) -> None:
        # A link is judged as written: whoever may write its folder could repoint it after the check.
        own = self.python("own")
        link = self.root / "writable" / "python3"
        link.parent.mkdir()
        link.symlink_to(own)
        link.parent.chmod(0o777)
        result = self.run_script(link)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.ran(), "")

    def test_a_candidate_in_a_folder_writable_for_a_foreign_group_is_skipped(self) -> None:
        own = self.python("own")
        link = self.root / "grouped" / "python3"
        link.parent.mkdir()
        link.symlink_to(own)
        link.parent.chmod(0o775)
        result = self.run_script(link)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.ran(), "")

    def test_a_candidate_in_a_folder_only_the_owner_writes_is_used(self) -> None:
        own = self.python("own")
        link = self.root / "fine" / "python3"
        link.parent.mkdir()
        link.symlink_to(own)
        self.assertEqual(self.run_script(link).returncode, 0)
        self.assertIn("own ", self.ran())


if __name__ == "__main__":
    unittest.main()
