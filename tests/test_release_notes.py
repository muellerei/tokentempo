"""scripts/release-notes.sh prints exactly one CHANGELOG section."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "release-notes.sh"
VERSION = "0.1.0-beta.1"


def run(*args, cwd=ROOT):
    return subprocess.run([str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True)


def section(text, version):
    """The lines under `## [version]` up to the next `## [`, trimmed at both ends."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"## [{version}]"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## [")), len(lines))
    return "\n".join(lines[start + 1 : end]).strip("\n") + "\n"


class ReleaseNotesTest(unittest.TestCase):
    def test_prints_exactly_the_section_of_the_version(self):
        expected = section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), VERSION)
        result = run(VERSION)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)
        self.assertNotIn("## [", result.stdout)

    def test_unknown_version_fails_without_output(self):
        result = run("9.9.9")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_version_is_a_plain_string_not_a_prefix_or_pattern(self):
        self.assertNotEqual(run("0.1.0").returncode, 0)
        self.assertNotEqual(run("0.1.0-beta").returncode, 0)
        self.assertNotEqual(run("0x1x0-beta.1").returncode, 0)

    def test_stops_at_the_next_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "CHANGELOG.md"
            log.write_text("# Changelog\n\n## [Unreleased]\n\n## [2.0.0] - x\n\nnew\n\n## [1.0.0] - y\n\nold\n", encoding="utf-8")
            result = run("2.0.0", str(log))
            self.assertEqual(result.stdout, "new\n")

    def test_empty_section_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "CHANGELOG.md"
            log.write_text("# Changelog\n\n## [2.0.0] - x\n\n## [1.0.0] - y\n\nold\n", encoding="utf-8")
            self.assertNotEqual(run("2.0.0", str(log)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
