"""install.sh in an isolated HOME; launchctl is a shim, so nothing outside the temp HOME is touched."""
import os
import plistlib
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "install.sh"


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
        self.assertTrue((data / "app/cli.py").is_file())
        self.assertTrue(os.access(data / "bin/tokentempo", os.X_OK))
        self.assertFalse((self.home / "Library/LaunchAgents").exists(), "no collector in core-only mode")
        self.assertFalse(self.launchctl_log.exists())
        self.assertFalse((self.home / ".claude").exists(), "no settings change in core-only mode")

    def test_the_copied_core_names_its_language(self) -> None:
        self.core_only()
        wrapper = self.home / "Library/Application Support/tokentempo/bin/tokentempo"
        out = subprocess.run([str(wrapper), "json"], env={**self.env, "LC_ALL": "de_DE.UTF-8"},
                             capture_output=True, text=True, check=True).stdout
        import json
        data = json.loads(out)
        self.assertEqual((data["language"], data["language_setting"]), ("de", "auto"))

    def test_the_app_build_refreshes_an_installed_core(self) -> None:
        build = (SCRIPT.parent / "app" / "build.sh").read_text()
        self.assertIn("install.sh\" --core-only", build)
        self.assertIn('-x "$core"', build, "a Mac without the core must not get a half install")


if __name__ == "__main__":
    unittest.main()
