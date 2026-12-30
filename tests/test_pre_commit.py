"""scripts/hooks/pre-commit picks the parts of scripts/check.sh by the staged files.

Run in a throwaway repository whose check.sh only prints its arguments.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "scripts" / "hooks" / "pre-commit"


class PreCommitTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        # Run from the hook itself, git has GIT_DIR and GIT_INDEX_FILE set and would write into the real repository.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.git("init", "-q")
        check = self.repo / "scripts" / "check.sh"
        check.parent.mkdir()
        check.write_text('#!/bin/sh\necho "parts: $*"\n', encoding="utf-8")
        check.chmod(0o755)
        shutil.copy(HOOK, self.repo / "hook")

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def parts(self, *staged: str) -> str:
        for name in staged:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
        if staged:
            self.git("add", "--", *staged)
        result = subprocess.run([str(self.repo / "hook")], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_docs_alone_run_the_core_tests(self) -> None:
        self.assertEqual(self.parts("docs/privacy.md", "CHANGELOG.md"), "parts: python")

    def test_the_release_workflow_alone_runs_the_core_tests(self) -> None:
        self.assertEqual(self.parts(".github/workflows/release.yml"), "parts: python")

    def test_the_interface_alone_adds_its_tests(self) -> None:
        self.assertEqual(self.parts("app/ui/index.html"), "parts: python ui")

    def test_the_shell_alone_adds_its_tests(self) -> None:
        self.assertEqual(self.parts("app/src-tauri/src/core.rs"), "parts: python rust")

    def test_the_core_adds_the_interface_tests_which_compare_their_texts_with_it(self) -> None:
        self.assertEqual(self.parts("src/tokentempo/i18n.py"), "parts: python ui")

    def test_the_cli_reference_adds_the_shell_tests_which_read_it(self) -> None:
        self.assertEqual(self.parts("docs/cli.md"), "parts: python rust")

    def test_mixed_files_run_every_part_once(self) -> None:
        self.assertEqual(self.parts("docs/cli.md", "app/ui-tests/a.mjs", "app/src-tauri/a.rs", "src/cli.py"),
                         "parts: python ui rust")

    def test_a_file_moved_out_of_a_folder_still_runs_the_tests_of_that_folder(self) -> None:
        self.parts("app/src-tauri/a.rs")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x")
        (self.repo / "docs").mkdir()
        self.git("mv", "app/src-tauri/a.rs", "docs/a.rs")
        self.assertEqual(self.parts(), "parts: python rust")

    def test_nothing_staged_runs_nothing(self) -> None:
        self.assertEqual(self.parts(), "")


if __name__ == "__main__":
    unittest.main()
