"""Spelling rule: "TokenTempo" is the Mac app, "tokentempo" is everything else.

Every hit of `git grep -n TokenTempo` must match an entry of ALLOWED
(file plus a snippet of the line, no line numbers). Later changes extend the list,
each entry with the reason it is allowed.
"""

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
    ("uninstall.sh", 'APP_LABEL="TokenTempo"'),
    ("uninstall.sh", "remove TokenTempo under System Settings"),
    # older installations named the login item plist after the app
    ("app/src-tauri/src/autostart.rs", "TokenTempo.plist"),
    ("app/src-tauri/src/lib.rs", "TokenTempo.plist"),
    ("docs/architektur.md", "TokenTempo.plist"),
    ("docs/datenschutz.md", "TokenTempo.plist"),
    ("docs/installation.md", "TokenTempo.plist"),
    ("tests/test_uninstall.py", "TokenTempo.plist"),
    ("tests/test_uninstall.py", '"/TokenTempo"'),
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


if __name__ == "__main__":
    unittest.main()
