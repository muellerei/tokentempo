"""Spelling rule: "TokenTempo" is the Mac app, "tokentempo" is everything else.

Every hit of `git grep -n TokenTempo` must match an entry of ALLOWED
(file plus a snippet of the line, no line numbers). Later changes extend the list,
each entry with the reason it is allowed.
"""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ALLOWED = [
    # the app bundle is named after the app
    ("README.md", "TokenTempo.app"),
    ("app/README.md", "TokenTempo.app"),
    ("app/build.sh", "TokenTempo.app"),
    ("app/build.sh", ".TokenTempo-XXXXXX"),
    ("docs/architektur.md", "TokenTempo.app"),
    ("docs/installation.md", "TokenTempo.app"),
    ("tests/test_uninstall.py", "TokenTempo.app"),
    # login item and notification entry carry the app name in System Settings
    ("app/README.md", "„TokenTempo“"),
    ("app/README.md", "für TokenTempo „App-Symbol"),
    ("docs/installation.md", "> TokenTempo"),
    ("docs/installation.md", "als „TokenTempo“"),
    ("docs/funktionen.md", "> TokenTempo „App-Symbol"),
    ("docs/entscheidungen.md", "Der Eintrag heißt jetzt „TokenTempo“"),
    ("uninstall.sh", 'APP_BUNDLE="$HOME/Applications/TokenTempo.app"'),
    ("uninstall.sh", "remove TokenTempo under System Settings"),
    # window title, menu bar, app menu, notification title, tray text and tooltip
    ("app/src-tauri/tauri.conf.json", '"productName": "TokenTempo"'),
    ("app/src-tauri/tauri.conf.json", '"title": "TokenTempo"'),
    ("app/src-tauri/src/appmenu.rs", 'title: "TokenTempo"'),
    ("app/src-tauri/src/menu.rs", '"TokenTempo"'),
    ("app/src-tauri/src/system.rs", 'title("TokenTempo")'),
    ("app/ui/desktop.test.mjs", 'label: "TokenTempo"'),
    ("app/ui/index.html", "<title>TokenTempo</title>"),
    ("app/ui/index.html", '"TokenTempo ?"'),
    ("app/ui/index.html", 'label: "TokenTempo"'),
    ("app/ui/index.html", 'toolTip: settings.trayClick'),
    # texts that explicitly mean the Mac app
    ("app/ui/index.html", "damit TokenTempo oben rechts"),
    ("app/ui/index.html", "<p class=\"note\">TokenTempo braucht einmal"),
    ("app/ui/index.html", "die TokenTempo-App"),
    ("docs/einstellungen.md", "Menü „TokenTempo“"),
    ("docs/funktionen.md", "„TokenTempo > "),
    # the glossary entry that defines the spelling rule
    ("GLOSSARY.md", '"TokenTempo" is the Mac app'),
    # this file
    ("tests/test_naming.py", ""),
]


class NamingTest(unittest.TestCase):
    def test_tokentempo_only_in_allowed_places(self):
        out = subprocess.run(["git", "grep", "-n", "TokenTempo"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout
        stray = []
        for hit in out.splitlines():
            path, _, rest = hit.split(":", 2)
            if not any(path == f and snippet in rest for f, snippet in ALLOWED):
                stray.append(hit)
        self.assertEqual(stray, [], "TokenTempo belongs to the Mac app only; use tokentempo elsewhere")

    def test_allowed_entries_are_used(self):
        out = subprocess.run(["git", "grep", "-n", "TokenTempo"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout
        hits = [(h.split(":", 2)[0], h.split(":", 2)[2]) for h in out.splitlines()]
        unused = [(f, s) for f, s in ALLOWED
                  if f != "tests/test_naming.py" and not any(p == f and s in r for p, r in hits)]
        self.assertEqual(unused, [], "remove entries that no longer match")


class FixedPathTest(unittest.TestCase):
    # A home folder other than the placeholder /Users/x/, or a folder below ~/Documents, names a developer machine.
    PATTERN = r"/Users/[A-Za-z0-9._-]+/|(~|\$HOME)/Documents/"
    PLACEHOLDERS = {"/Users/x/"}

    def test_no_machine_specific_paths_in_tracked_files(self):
        if shutil.which("git") is None or not (ROOT / ".git").exists():
            self.skipTest("not a git checkout")
        done = subprocess.run(["git", "grep", "-n", "-o", "-E", self.PATTERN], cwd=ROOT, capture_output=True, text=True)
        self.assertIn(done.returncode, (0, 1), done.stderr)
        hits = [line for line in done.stdout.splitlines() if line.split(":", 2)[2] not in self.PLACEHOLDERS]
        self.assertEqual(hits, [], "no path of a developer machine in tracked files; say what to run in the cloned folder")

if __name__ == "__main__":
    unittest.main()
