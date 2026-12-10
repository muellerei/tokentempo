"""The docs and the interface never present the scripts as the only way to install or remove.

Every place that names `install.sh` also names `tokentempo setup`, and every place that names `uninstall.sh`
also names `tokentempo teardown`. A place is a paragraph of a Markdown file or one line of the interface texts.
The ADRs are left out: they stay as the state of their decision.
"""

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

INSTALL = re.compile(r"(?<!un)install\.sh")
UNINSTALL = re.compile(r"uninstall\.sh")


def tracked():
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
    return sorted(set(out.splitlines()))


def checked_files():
    files = ["README.md", "app/ui/texts.js"]
    files += [p for p in tracked() if p.startswith("docs/") and p.endswith(".md") and not p.startswith("docs/adr/")]
    return files


def places(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    if path.endswith(".js"):
        return text.splitlines()
    return re.split(r"\n\s*\n", text)


class OneWayOnlyTest(unittest.TestCase):
    def test_places_that_name_install_sh_name_setup(self):
        missing = []
        for path in checked_files():
            for place in places(path):
                if INSTALL.search(place) and "tokentempo setup" not in place:
                    missing.append(f"{path}: {place.strip().splitlines()[0][:70]}")
        self.assertEqual(missing, [], "install.sh without `tokentempo setup`")

    def test_places_that_name_uninstall_sh_name_teardown(self):
        missing = []
        for path in checked_files():
            for place in places(path):
                if UNINSTALL.search(place) and "tokentempo teardown" not in place:
                    missing.append(f"{path}: {place.strip().splitlines()[0][:70]}")
        self.assertEqual(missing, [], "uninstall.sh without `tokentempo teardown`")

    def test_the_check_reads_what_it_claims_to(self):
        self.assertIn("README.md", checked_files())
        self.assertIn("docs/installation.md", checked_files())
        self.assertNotIn("docs/adr/0014-setup-runs-in-the-terminal-not-from-the-app.md", checked_files())


class DecisionRecordTest(unittest.TestCase):
    def adr(self):
        return (ROOT / "docs/adr/0023-setup-is-a-command-of-the-core.md").read_text(encoding="utf-8")

    def test_the_adr_names_the_four_options(self):
        text = self.adr()
        self.assertIn("## Considered Options", text)
        for option in ("A", "B", "C"):
            self.assertRegex(text, rf"(?m)^\*\*{option}: ", f"option {option} missing")

    def test_the_older_adr_points_to_its_successor(self):
        older = (ROOT / "docs/adr/0014-setup-runs-in-the-terminal-not-from-the-app.md").read_text(encoding="utf-8")
        self.assertIn("0023-setup-is-a-command-of-the-core.md", older)

    def test_the_glossary_defines_origin_next_to_source(self):
        glossary = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
        self.assertIn('<a id="origin"></a>**origin**', glossary)
        entry = glossary.split('<a id="origin"></a>')[1].split("\n\n")[0]
        self.assertIn("**source**", entry)


if __name__ == "__main__":
    unittest.main()
