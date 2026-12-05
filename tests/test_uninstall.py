"""uninstall.sh against a rebuilt installation in an isolated HOME; launchctl and defaults are shims."""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "uninstall.sh"
LOADED = "TOKENTEMPO_TEST_LOADED"
RUNNING = "TOKENTEMPO_TEST_RUNNING"


class UninstallTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.bin = root / "bin"
        self.bin.mkdir()
        self.log = root / "launchctl.log"
        # `print` shows a loaded service only when the test says so; `bootout` is only logged.
        self.shim("launchctl", f'echo "$@" >> "{self.log}"\n'
                  f'if [ "$1" = print ] && [ -n "${LOADED}" ]; then echo "path = ${LOADED}"; fi\n')
        self.shim("defaults", "exit 1\n")
        # The app counts as running when the test says so, until osascript asked it to quit.
        self.procs = root / "procs.log"
        quit_mark = root / "quit"
        self.shim("pgrep", f'[ -n "${RUNNING}" ] && [ ! -e "{quit_mark}" ]\n')
        self.shim("osascript", f'echo "osascript $*" >> "{self.procs}"; touch "{quit_mark}"\n')
        self.shim("pkill", f'echo "pkill $*" >> "{self.procs}"\n')
        self.plist = self.home / "Library/LaunchAgents/TokenTempo.plist"
        self.app = self.home / "Applications/TokenTempo.app"
        self.data = self.home / "Library/Application Support/tokentempo"
        # What the app itself keeps: marker folder, WebKit storage (localStorage) and its caches.
        self.app_dirs = [self.home / "Library" / sub / "io.github.tokentempo.app"
                         for sub in ("Application Support", "WebKit", "Caches")]
        self.prefs = self.home / "Library/Preferences/io.github.tokentempo.app.plist"
        for d in (self.plist.parent, self.app / "Contents", self.data, self.prefs.parent, *self.app_dirs):
            d.mkdir(parents=True)
        self.prefs.write_text("<plist/>")
        (self.app_dirs[0] / "first-run-done").write_text("")
        self.plist.write_text("<plist/>")

    def shim(self, name: str, body: str) -> None:
        p = self.bin / name
        p.write_text("#!/bin/sh\n" + body)
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def run_script(self, *args: str, loaded: str = "", running: str = "") -> str:
        env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", LOADED: loaded, RUNNING: running}
        r = subprocess.run(["/bin/bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=True)
        return r.stdout

    def bootouts(self) -> list:
        return [l for l in (self.log.read_text().splitlines() if self.log.exists() else []) if l.startswith("bootout")]

    def test_without_purge_the_login_item_goes_and_app_and_data_stay(self) -> None:
        out = self.run_script()
        self.assertFalse(self.plist.exists())
        self.assertTrue(self.app.exists())
        self.assertTrue(self.data.exists())
        self.assertIn("login item", out)
        self.assertIn(str(self.app), out)
        self.assertIn(str(self.data), out)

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
        out = self.run_script("--purge")
        self.assertFalse(self.plist.exists())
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
        self.assertIn('io.github.tokentempo.app" to quit', self.procs.read_text())

    def test_no_quit_when_the_app_is_not_running(self) -> None:
        self.run_script()
        self.assertFalse(self.procs.exists())

    def test_bootout_only_when_launchd_has_this_plist_loaded(self) -> None:
        self.run_script()
        self.assertEqual([l for l in self.bootouts() if l.endswith("/TokenTempo")], [])

    def test_loaded_login_item_is_booted_out(self) -> None:
        self.run_script(loaded=str(self.plist))
        self.assertTrue([l for l in self.bootouts() if l.endswith("/TokenTempo")])

    def test_same_label_loaded_from_another_home_is_left_alone(self) -> None:
        self.run_script(loaded="/Users/someone/Library/LaunchAgents/TokenTempo.plist")
        self.assertEqual([l for l in self.bootouts() if l.endswith("/TokenTempo")], [])


if __name__ == "__main__":
    unittest.main()
