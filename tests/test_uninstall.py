"""uninstall.sh against a rebuilt installation in an isolated HOME; launchctl and defaults are shims."""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "uninstall.sh"
RUNNING = "TOKENTEMPO_TEST_RUNNING"


class UninstallTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.bin = root / "bin"
        self.bin.mkdir()
        self.shim("launchctl", "exit 0\n")
        self.shim("defaults", "exit 1\n")
        # The app counts as running when the test says so, until osascript asked it to quit.
        self.procs = root / "procs.log"
        quit_mark = root / "quit"
        self.shim("pgrep", f'[ -n "${RUNNING}" ] && [ ! -e "{quit_mark}" ]\n')
        self.shim("osascript", f'echo "osascript $*" >> "{self.procs}"; touch "{quit_mark}"\n')
        self.shim("pkill", f'echo "pkill $*" >> "{self.procs}"\n')
        self.app = self.home / "Applications/TokenTempo.app"
        self.data = self.home / "Library/Application Support/tokentempo"
        # What the app itself keeps: marker folder, WebKit storage (localStorage) and its caches.
        self.app_dirs = [self.home / "Library" / sub / "io.github.muellerei.tokentempo"
                         for sub in ("Application Support", "WebKit", "Caches")]
        self.prefs = self.home / "Library/Preferences/io.github.muellerei.tokentempo.plist"
        for d in (self.app / "Contents", self.data, self.prefs.parent, *self.app_dirs):
            d.mkdir(parents=True)
        self.prefs.write_text("<plist/>")
        (self.data / "history.sqlite3").write_text("")
        (self.app_dirs[0] / "first-run-done").write_text("")

    def shim(self, name: str, body: str) -> None:
        p = self.bin / name
        p.write_text("#!/bin/sh\n" + body)
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def run_script(self, *args: str, running: str = "") -> str:
        env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", RUNNING: running}
        r = subprocess.run(["/bin/bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=True)
        return r.stdout

    def combined_run(self, *args: str) -> str:
        env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", RUNNING: ""}
        r = subprocess.run(["/bin/bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=True)
        return r.stdout + r.stderr

    def stderr_of_run(self, *args: str) -> str:
        env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", RUNNING: ""}
        r = subprocess.run(["/bin/bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=True)
        return r.stderr

    def test_without_purge_the_login_item_goes_and_app_and_data_stay(self) -> None:
        out = self.combined_run()
        self.assertTrue(self.app.exists())
        self.assertTrue(self.data.exists())
        self.assertIn("login item", out)
        self.assertIn(str(self.app), out)
        self.assertIn(str(self.data), out)

    def fake_app_binary(self, exit_code: int) -> Path:
        calls = Path(self.tmp.name) / "app-calls.log"
        exe = self.app / "Contents/MacOS/tokentempo-app"
        exe.parent.mkdir(parents=True)
        exe.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\nexit {exit_code}\n')
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        return calls

    def test_the_app_unregisters_its_system_login_item(self) -> None:
        # Only the app can undo an SMAppService registration; the shell has no way to.
        calls = self.fake_app_binary(0)
        self.run_script()
        self.assertEqual(calls.read_text().split(), ["--unregister-login-item"])

    def test_a_failed_unregister_is_reported_but_not_fatal(self) -> None:
        self.fake_app_binary(1)
        self.assertIn("System Settings", self.stderr_of_run())

    def test_an_app_that_ignores_the_switch_is_stopped(self) -> None:
        # A build from before the switch existed opens the app normally and never returns.
        exe = self.app / "Contents/MacOS/tokentempo-app"
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\nexec sleep 60\n")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", RUNNING: ""}
        # Own session, so a hanging script and its app can be killed together and nothing stays behind.
        p = subprocess.Popen(["/bin/bash", str(SCRIPT)], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            _, err = p.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, 9)
            p.communicate()
            self.fail("uninstall.sh hung on an app that ignores --unregister-login-item")
        self.assertEqual(p.returncode, 0)
        self.assertIn("System Settings", err)

    def test_a_deleted_app_that_had_run_still_gets_the_manual_hint(self) -> None:
        # The marker proves the app ran and probably registered its login item, which stays in the
        # system settings once the app is gone.
        self.assertTrue((self.app_dirs[0] / "first-run-done").exists())
        self.assertIn("System Settings", self.stderr_of_run())

    def test_the_hint_survives_purge(self) -> None:
        self.assertIn("System Settings", self.stderr_of_run("--purge"))

    def test_no_hint_when_the_app_never_ran(self) -> None:
        (self.app_dirs[0] / "first-run-done").unlink()
        self.assertNotIn("System Settings", self.stderr_of_run())

    def test_without_purge_the_apps_own_folders_stay(self) -> None:
        self.run_script()
        for d in self.app_dirs:
            self.assertTrue(d.exists(), d)

    def test_purge_removes_the_apps_marker_and_webkit_data(self) -> None:
        out = self.run_script("--purge")
        for d in self.app_dirs:
            self.assertFalse(d.exists(), d)
            self.assertIn(str(d), out)

    def test_purge_removes_app_and_data_too(self) -> None:
        out = self.combined_run("--purge")
        self.assertFalse(self.app.exists())
        self.assertFalse(self.data.exists())
        self.assertIn("login item", out)
        self.assertIn(str(self.app), out)

    def test_purge_removes_the_apps_preferences(self) -> None:
        out = self.run_script("--purge")
        self.assertFalse(self.prefs.exists())
        self.assertIn(str(self.prefs), out)

    def test_without_purge_the_apps_preferences_stay(self) -> None:
        self.run_script()
        self.assertTrue(self.prefs.exists())

    def test_a_running_app_is_asked_to_quit(self) -> None:
        # Otherwise it keeps showing its last values and writes its data and login item back.
        self.run_script(running="1")
        self.assertIn('io.github.muellerei.tokentempo" to quit', self.procs.read_text())

    def test_no_quit_when_the_app_is_not_running(self) -> None:
        self.run_script()
        self.assertFalse(self.procs.exists())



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
        return subprocess.run(["/bin/bash", str(SCRIPT), "--dry-run"], env=env, capture_output=True, text=True)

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
