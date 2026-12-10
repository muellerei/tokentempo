"""The version stands in one place (`__version__`) and every other file agrees with it."""

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tokentempo import __version__, sources  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TAURI = ROOT / "app" / "src-tauri"


def cargo_toml_version():
    text = (TAURI / "Cargo.toml").read_text(encoding="utf-8")
    package = re.search(r"^\[package\]\n(.*?)(?=^\[)", text, re.S | re.M).group(1)
    return re.search(r'^version = "([^"]+)"', package, re.M).group(1)


def cargo_lock_version():
    text = (TAURI / "Cargo.lock").read_text(encoding="utf-8")
    return re.search(r'name = "tokentempo-app"\nversion = "([^"]+)"', text).group(1)


class VersionTest(unittest.TestCase):
    def test_core_version_is_the_first_beta(self):
        self.assertEqual(__version__, "0.1.0-beta.1")

    def test_cargo_toml_matches_core(self):
        self.assertEqual(cargo_toml_version(), __version__)

    def test_cargo_lock_matches_core(self):
        # cargo build --locked fails when the lock file names another version
        self.assertEqual(cargo_lock_version(), __version__)

    def test_tauri_conf_takes_the_version_from_cargo_toml(self):
        conf = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
        # Tauri v2 falls back to Cargo.toml when `version` is absent: one source less to drift.
        self.assertNotIn("version", conf)

    def test_changelog_has_a_section_for_the_version(self):
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(text, rf"(?m)^## \[{re.escape(__version__)}\] - ")

    def test_user_agent_is_derived_from_the_version(self):
        self.assertEqual(sources.USER_AGENT, f"tokentempo/{__version__}")


if __name__ == "__main__":
    unittest.main()
