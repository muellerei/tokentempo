"""Spelling rule: "TokenTempo" is the Mac app, "tokentempo" is everything else.

Every hit of `git grep -n TokenTempo` must match an entry of ALLOWED
(file plus a snippet of the line, no line numbers). Later changes extend the list,
each entry with the reason it is allowed.
"""

import re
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
    ("docs/architecture.md", "TokenTempo.app"),
    ("docs/cli.md", "TokenTempo.app"),
    ("CHANGELOG.md", "TokenTempo.app"),
    ("docs/installation.md", "TokenTempo.app"),
    ("tests/test_uninstall.py", "TokenTempo.app"),
    ("tests/test_installer.py", "TokenTempo.app"),
    ("tests/test_doctor.py", "TokenTempo.app"),
    # the release builds the app and names its zip after it
    (".github/workflows/release.yml", "TokenTempo-"),
    (".github/workflows/release.yml", "TokenTempo.app"),
    ("tests/test_release_workflow.py", "TokenTempo-"),
    ("scripts/check-app-bundle.sh", "TokenTempo.app"),
    ("tests/test_check_app_bundle.py", "TokenTempo.app"),
    ("tests/test_check_app_bundle.py", '"TokenTempo"'),
    ("CHANGELOG.md", "TokenTempo-<version>"),
    ("docs/architecture.md", "TokenTempo-<version>"),
    ("docs/adr/0024-the-formula-ships-the-app-prebuilt.md", "TokenTempo-<version>"),
    # the docs on installing the ready-built app name the bundle, the zip and the release file
    ("README.md", "TokenTempo-<version>"),
    ("docs/installation.md", "TokenTempo-<version>"),
    ("docs/agent-install.md", "TokenTempo.app"),
    # login item and notification entry carry the app name in System Settings
    ("app/README.md", 'login item "TokenTempo"'),
    ("app/README.md", '"Badge app icon" for TokenTempo'),
    ("docs/installation.md", "> TokenTempo"),
    ("docs/installation.md", 'as "TokenTempo"'),
    ("docs/features.md", "> TokenTempo"),
    ("src/tokentempo/ownership.py", '"TokenTempo.app"'),
    ("src/tokentempo/installer.py", "remove TokenTempo under System Settings"),
    # window title, menu bar, app menu, notification title, tray text and tooltip
    ("app/src-tauri/tauri.conf.json", '"productName": "TokenTempo"'),
    ("app/src-tauri/tauri.conf.json", '"title": "TokenTempo"'),
    ("app/src-tauri/src/appmenu.rs", 'AppMenu::new("TokenTempo")'),
    ("app/src-tauri/src/menu.rs", '"TokenTempo"'),
    ("app/src-tauri/src/menu.rs", '"Hide TokenTempo"'),
    ("app/src-tauri/src/menu.rs", '"Quit TokenTempo"'),

    ("app/src-tauri/src/notifications.rs", 'TITLE: &str = "TokenTempo"'),
    ("app/ui-tests/desktop.test.mjs", 'label: "TokenTempo"'),
    ("app/ui/index.html", "<title>TokenTempo</title>"),
    ("app/ui/index.html", '"TokenTempo ?"'),
    ("app/ui/index.html", 'label: "TokenTempo"'),
    ("app/ui/index.html", ': settings.trayClick === "menu" ? "TokenTempo"'),
    # texts that explicitly mean the Mac app
    ("app/ui/texts.js", "fehlt TokenTempo oben rechts"),
    ("app/ui/texts.js", "Without it TokenTempo is missing"),
    ("app/ui/texts.js", "TokenTempo braucht einmal"),
    ("app/ui/texts.js", "TokenTempo needs the small data core"),
    ("app/ui/texts.js", "die TokenTempo-App"),
    ("app/ui/texts.js", "The TokenTempo app shows"),
    ("app/ui/texts.js", "TokenTempo ausblenden"),
    ("app/ui/texts.js", "TokenTempo beenden"),
    ("app/ui/texts.js", "Hide TokenTempo"),
    ("app/ui/texts.js", "Quit TokenTempo"),
    ("app/ui/texts.js", "Klick: TokenTempo ein- und ausblenden"),
    ("app/ui/texts.js", "Click: show or hide TokenTempo"),
    ("app/ui/texts.js", "kein Dock-Abzeichen von TokenTempo"),
    ("app/ui/texts.js", "no Dock badge from TokenTempo"),
    ("app/ui-tests/notifications.test.mjs", "kein Dock-Abzeichen von TokenTempo"),
    ("app/ui-tests/notifications.test.mjs", "no Dock badge from TokenTempo"),
    ("app/ui-tests/language.test.mjs", "TokenTempo app shows real values"),
    ("app/ui-tests/language.test.mjs", '"TokenTempo ausblenden", "Andere ausblenden", "TokenTempo beenden"'),
    ("app/ui-tests/language.test.mjs", '"Hide TokenTempo", "Hide Others", "Quit TokenTempo"'),
    ("docs/settings.md", 'the "TokenTempo" menu'),
    ("docs/features.md", '"TokenTempo > '),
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


class DocFileNamesTest(unittest.TestCase):
    # Names directly under docs/. The ADRs live in docs/adr/, the README images in docs/images/. docs/agents/ is ignored and not tracked.
    NAMES = {
        "README.md", "architecture.md", "cli.md", "data-sources.md", "design.md", "features.md", "forecast.md",
        "installation.md", "mcp.md", "privacy.md", "settings.md", "agent-install.md", "accuracy.md",
    }

    def test_docs_have_english_names(self):
        out = subprocess.run(["git", "ls-files", "docs"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
        stray = [f for f in out.splitlines()
                 if not (f.startswith(("docs/adr/", "docs/images/")) or f[len("docs/"):] in self.NAMES)]
        self.assertEqual(stray, [], "docs/ holds only the English file names of this list")


class DocLanguageTest(unittest.TestCase):
    """The documentation is English: no German letters and no German function words outside code."""

    EXTRA_FILES = ["README.md", "SECURITY.md", "CONTRIBUTING.md", "GLOSSARY.md", "skills/tokentempo/SKILL.md",
                   "app/README.md"]
    LETTERS = re.compile("[äöüßÄÖÜẞ]")
    WORDS = re.compile(r"\b(und|nicht|oder|wird|werden|auch)\b", re.IGNORECASE)
    FENCE = re.compile(r"^\s*(```|~~~)")
    INLINE_CODE = re.compile(r"`+[^`\n]*`+")

    # (file, snippet, reason): the snippet is removed from the text before the check.
    EXCEPTIONS = [
    ]

    def files(self):
        out = subprocess.run(["git", "ls-files", "docs"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
        tracked = [f for f in out.splitlines() if f.endswith(".md")]
        return tracked + [f for f in self.EXTRA_FILES if (ROOT / f).exists()]

    def prose(self, path):
        """Yield (line number, line) outside fenced code blocks, inline code removed."""
        fence = None
        text = (ROOT / path).read_text(encoding="utf-8")
        for _, snippet, _ in [e for e in self.EXCEPTIONS if e[0] == path]:
            text = text.replace(snippet, "")
        for number, line in enumerate(text.splitlines(), 1):
            match = self.FENCE.match(line)
            if match:
                fence = match.group(1) if fence is None else (None if match.group(1) == fence else fence)
                continue
            if fence is None:
                yield number, self.INLINE_CODE.sub("", line)

    def test_no_german_left(self):
        stray = []
        for path in self.files():
            for number, line in self.prose(path):
                found = self.LETTERS.findall(line) + self.WORDS.findall(line)
                if found:
                    stray.append(f"{path}:{number}: {', '.join(sorted(set(found)))}")
        self.assertEqual(stray, [], "German letter or word outside code; translate it or add a reasoned exception")

    def test_exceptions_are_used(self):
        unused = [(f, s) for f, s, _ in self.EXCEPTIONS if s not in (ROOT / f).read_text(encoding="utf-8")]
        self.assertEqual(unused, [], "remove exceptions that no longer match")


if __name__ == "__main__":
    unittest.main()
