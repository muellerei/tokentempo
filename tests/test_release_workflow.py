"""release.yml: the job that runs foreign build code holds no right to publish or to sign, and the zip of the
app reaches the jobs after it only as an artifact whose digest is checked on download (ADR 0026)."""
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

    def test_the_jobs_after_the_build_do_not_build_and_only_publish_signs_or_writes(self) -> None:
        after = {name: text for name, text in jobs().items() if name != "build"}
        self.assertEqual(sorted(after), ["publish", "rehearsal"])
        for text in after.values():
            self.assertIn("needs: build", text)
            self.assertNotIn("cargo", text)
        self.assertIn("contents: write", after["publish"])

    def test_the_rehearsal_job_holds_a_read_token_only_and_publishes_and_signs_nothing(self) -> None:
        rehearsal = jobs()["rehearsal"]
        self.assertIn("workflow_dispatch", rehearsal)
        for right in ("contents: write", "id-token", "attestations", "gh release", "attest-build-provenance"):
            self.assertNotIn(right, rehearsal)

    def test_the_zip_goes_from_the_build_to_the_later_jobs_as_an_artifact(self) -> None:
        all_jobs = jobs()
        self.assertIn("actions/upload-artifact", all_jobs["build"])
        for name in ("publish", "rehearsal"):
            self.assertIn("actions/download-artifact", all_jobs[name])
        self.assertNotIn("actions/download-artifact", all_jobs["build"])

    def test_every_download_of_the_zip_stops_on_a_digest_mismatch(self) -> None:
        # The check between the jobs is the one of download-artifact; it is set on purpose, not left to the default.
        for name in ("publish", "rehearsal"):
            text = jobs()[name]
            self.assertEqual(text.count("actions/download-artifact"), text.count("digest-mismatch: error"), name)

    def test_the_release_carries_the_source_archive_and_the_zip_and_attests_both_before_it_exists(self) -> None:
        publish = jobs()["publish"]
        self.assertIn(
            'gh release create "$GITHUB_REF_NAME" "tokentempo-$VERSION.tar.gz" "dist/TokenTempo-$VERSION-universal.zip" \\\n',
            publish,
        )
        attest = publish.index("attest-build-provenance")
        self.assertIn("dist/TokenTempo-${{ env.VERSION }}-universal.zip", publish[attest:])
        self.assertIn("tokentempo-${{ env.VERSION }}.tar.gz", publish[attest:])
        self.assertLess(attest, publish.index("gh release create"))

    def test_only_the_build_runs_on_a_mac_and_the_later_jobs_need_no_mac_tool(self) -> None:
        all_jobs = jobs()
        self.assertIn("runs-on: macos-15\n", all_jobs["build"])
        for name in ("publish", "rehearsal"):
            self.assertIn("runs-on: ubuntu-24.04\n", all_jobs[name], name)
            for tool in ("ditto", "codesign", "lipo", "hdiutil", "xcrun"):
                self.assertNotRegex(all_jobs[name], rf"\b{tool}\b", name)

    def test_the_build_job_leaves_no_token_in_the_checkout(self) -> None:
        self.assertIn("persist-credentials: false", jobs()["build"])


if __name__ == "__main__":
    unittest.main()
