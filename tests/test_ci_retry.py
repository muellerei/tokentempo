"""scripts/ci-retry.sh starts a run again only when GitHub had no runner for every job that failed.

`gh` is replaced by a stand-in in PATH that answers from a scenario file and notes each call: nothing here reaches
GitHub.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ci-retry.sh"
NO_RUNNER = "The job was not acquired by Runner of type hosted even after multiple attempts"
NOTICE = "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."

FAKE_GH = '''#!{python}
import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
state = json.loads((here / "state.json").read_text())
args = sys.argv[1:]
with (here / "calls").open("a") as log:
    log.write(" ".join(args) + "\\n")

def save():
    (here / "state.json").write_text(json.dumps(state))

attempts = state["attempts"]
if args[:2] == ["run", "rerun"]:
    state["reruns"] += 1
    state["stale"] = state["lag"]  # GitHub shows the old attempt for a moment longer
    save()
    sys.exit(state["rerun_exit"])
path = args[1].split("?")[0].split("/")
if path[-1] == "annotations":
    messages = state["annotations"].get(path[-2])
    if messages is None:
        sys.exit("HTTP 404")
    print(json.dumps([{{"message": m}} for m in messages]))
elif path[-1] == "jobs":
    number = int(path[-2])
    print(json.dumps({{"jobs": attempts[min(number, len(attempts)) - 1]}}))
else:
    number = 1 + state["reruns"]
    if state["stale"]:
        state["stale"] -= 1
        number -= 1
    status = "in_progress" if state["running"] else "completed"
    state["running"] = max(0, state["running"] - 1)
    save()
    jobs = attempts[min(number, len(attempts)) - 1]
    # A run that could not start has no job at all.
    failed = not jobs or any(j["conclusion"] not in ("success", "skipped") for j in jobs)
    conclusion = None if status != "completed" else "failure" if failed else "success"
    print(json.dumps({{"status": status, "run_attempt": number, "conclusion": conclusion}}))
'''


def job(number: int, conclusion: str = "success", name: str = "build") -> dict:
    return {"id": number, "name": name, "conclusion": conclusion, "html_url": f"https://example.invalid/job/{number}"}


class CiRetryTest(unittest.TestCase):
    def run_script(self, attempts: list, annotations: "dict | None" = None, args: tuple = ("42", "o/r"),
                   running: int = 0, lag: int = 0, rerun_exit: int = 0) -> "tuple[int, str]":
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        gh = folder / "gh"
        gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
        gh.chmod(0o755)
        (folder / "state.json").write_text(json.dumps({
            "attempts": attempts, "annotations": {str(k): v for k, v in (annotations or {}).items()},
            "reruns": 0, "stale": 0, "lag": lag, "running": running, "rerun_exit": rerun_exit}))
        env = dict(os.environ, PATH=f"{folder}{os.pathsep}{os.environ['PATH']}", CI_RETRY_WAIT="0")
        result = subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)
        calls = folder / "calls"
        self.calls = calls.read_text().splitlines() if calls.exists() else []
        return result.returncode, result.stdout + result.stderr

    def reruns(self) -> "list[str]":
        return [call for call in self.calls if call.startswith("run rerun")]

    def test_a_successful_run_needs_no_restart(self) -> None:
        code, out = self.run_script([[job(1), job(2, "skipped", "publish")]])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.reruns(), [])

    def test_waits_until_the_run_has_ended(self) -> None:
        code, out = self.run_script([[job(1)]], running=3)
        self.assertEqual(code, 0, out)
        self.assertEqual(len([c for c in self.calls if c == "api repos/o/r/actions/runs/42"]), 4)

    def test_a_job_without_a_runner_is_started_again(self) -> None:
        code, out = self.run_script([[job(1, "cancelled"), job(2, "skipped", "publish")], [job(3)]],
                                    {1: [NO_RUNNER, NOTICE]})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.reruns(), ["run rerun 42 --failed --repo o/r"])

    def test_the_old_attempt_is_not_judged_a_second_time(self) -> None:
        code, out = self.run_script([[job(1, "cancelled")], [job(2)]], {1: [NO_RUNNER]}, lag=3)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.reruns()), 1, out)

    def test_gives_up_after_five_restarts(self) -> None:
        code, out = self.run_script([[job(1, "cancelled")]], {1: [NO_RUNNER]})
        self.assertEqual(code, 1, out)
        self.assertEqual(len(self.reruns()), 5)

    def test_a_job_cancelled_by_hand_is_not_started_again(self) -> None:
        code, out = self.run_script([[job(1, "cancelled")]], {1: ["The operation was canceled."]})
        self.assertEqual(code, 1, out)
        self.assertEqual(self.reruns(), [])
        self.assertIn("build", out)
        self.assertIn("https://example.invalid/job/1", out)

    def test_one_job_that_failed_otherwise_stops_the_restart(self) -> None:
        code, out = self.run_script([[job(1, "cancelled"), job(2, "failure", "publish")]],
                                    {1: [NO_RUNNER], 2: ["Process completed with exit code 1."]})
        self.assertEqual(code, 1, out)
        self.assertEqual(self.reruns(), [])
        self.assertIn("publish", out)
        self.assertIn("https://example.invalid/job/2", out)

    def test_annotations_that_cannot_be_read_stop_the_restart(self) -> None:
        code, out = self.run_script([[job(1, "cancelled")]])
        self.assertEqual(code, 1, out)
        self.assertEqual(self.reruns(), [])
        self.assertIn("https://example.invalid/job/1", out)

    def test_a_failed_run_without_a_failed_job_is_not_started_again(self) -> None:
        code, out = self.run_script([[]])
        self.assertEqual(code, 1, out)
        self.assertIn("without a failed job", out)
        self.assertEqual(self.reruns(), [])

    def test_a_restart_that_gh_refuses_ends_with_an_error(self) -> None:
        code, out = self.run_script([[job(1, "cancelled")]], {1: [NO_RUNNER]}, rerun_exit=1)
        self.assertEqual(code, 1, out)
        self.assertEqual(len(self.reruns()), 1)

    def test_without_a_repository_gh_takes_the_one_of_the_folder(self) -> None:
        code, out = self.run_script([[job(1, "cancelled")], [job(2)]], {1: [NO_RUNNER]}, args=("42",))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls[0], "api repos/{owner}/{repo}/actions/runs/42")
        self.assertEqual(self.reruns(), ["run rerun 42 --failed"])

    def test_a_wrong_call_reaches_no_gh(self) -> None:
        for args in ((), ("abc",), ("1", "o/r", "x")):
            code, out = self.run_script([[job(1)]], args=args)
            self.assertEqual((code, self.calls), (2, []), out)


if __name__ == "__main__":
    unittest.main()
