"""release.yml: the job that runs foreign build code holds no right to publish or to sign."""
import re
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml"


def jobs() -> "dict[str, str]":
    """The text of each job (stdlib only, no YAML parser): from ``  name:`` below ``jobs:`` to the next job."""
    text = WORKFLOW.read_text(encoding="utf-8")
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([a-z-]+):\n", body)
    return dict(zip(parts[1::2], parts[2::2]))


class ReleaseWorkflowTest(unittest.TestCase):
    def test_the_workflow_itself_grants_read_only(self) -> None:
        top = WORKFLOW.read_text(encoding="utf-8").split("\njobs:\n", 1)[0]
        block = top.split("\npermissions:\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(block.split(), ["contents:", "read"])

    def test_the_build_job_runs_cargo_with_no_write_and_no_signing_right(self) -> None:
        build = jobs()["build"]
        self.assertIn("cargo tauri build", build)
        for right in ("contents: write", "id-token", "attestations", "gh release"):
            self.assertNotIn(right, build)

    def test_only_the_jobs_after_the_build_sign_or_publish_and_none_of_them_builds(self) -> None:
        after = {name: text for name, text in jobs().items() if name != "build"}
        self.assertEqual(sorted(after), ["publish", "rehearsal"])
        for name, text in after.items():
            self.assertIn("needs: build", text, name)
            self.assertNotIn("cargo", text, name)
        self.assertIn("contents: write", after["publish"])
        self.assertNotIn("contents: write", after["rehearsal"])

    def test_the_build_job_leaves_no_token_in_the_checkout(self) -> None:
        self.assertIn("persist-credentials: false", jobs()["build"])


if __name__ == "__main__":
    unittest.main()
