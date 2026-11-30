"""R0 / AK27: baseline of model family shares for main sessions and subagents."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from helpers import TempHomeTestCase

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import cli  # noqa: E402

from tokentempo import costs, paths  # noqa: E402

DAY = 86400
# weight per response: 10 + 5 + 20 + 0.1 * 100 = 45
USAGE = {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 100}


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def response(ts: float, msg_id: str, model: str, sidechain: bool = False, branch: str = "feature-x") -> dict:
    return {"timestamp": iso(ts), "requestId": "r-" + msg_id, "cwd": "/work/app", "gitBranch": branch,
            "isSidechain": sidechain,
            "message": {"id": msg_id, "model": model, "usage": USAGE, "content": "secret prompt"}}


def write_logs(root: Path, now: float) -> None:
    session = root / "proj"
    (session / "s1" / "subagents").mkdir(parents=True)
    main = [
        response(now - DAY, "m1", "claude-opus-5-5"),
        response(now - DAY, "m1", "claude-opus-5-5"),           # duplicate line, counts once
        response(now - 2 * DAY, "m2", "claude-opus-5-5", branch="main"),
        response(now - 3 * DAY, "m3", "claude-sonnet-5-5"),
        response(now - 3 * DAY, "m4", "<synthetic>"),            # never counts
        response(now - 20 * DAY, "m5", "claude-opus-5-5"),      # outside 14 days
        {"type": "user", "timestamp": iso(now - DAY), "message": {"content": "secret prompt"}},
    ]
    (session / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in main) + "\n")
    agent = [response(now - DAY, "a1", "claude-sonnet-5-5", sidechain=True)]
    (session / "s1" / "subagents" / "agent-x.jsonl").write_text(json.dumps(agent[0]) + "\n")
    # the same response also copied into the main log must not count twice
    with (session / "s1.jsonl").open("a") as handle:
        handle.write(json.dumps(agent[0]) + "\n")


class BaselineComputeTests(TempHomeTestCase):
    def test_shares_per_role_and_family(self) -> None:
        now = time.time()
        root = Path(self._tmp.name) / "logs"
        write_logs(root, now)
        result = costs.baseline(now=now, roots=[root])
        self.assertEqual(result["window_days"], 14)
        self.assertAlmostEqual(result["total_weighted"], 180.0)
        main, sub = result["roles"]["main"], result["roles"]["subagent"]
        self.assertAlmostEqual(main["share"], 0.75)
        self.assertAlmostEqual(main["families"]["opus"]["weighted"], 90.0)
        self.assertAlmostEqual(main["families"]["opus"]["share"], 0.5)
        self.assertAlmostEqual(main["families"]["sonnet"]["share"], 0.25)
        self.assertAlmostEqual(sub["share"], 0.25)
        self.assertEqual(set(sub["families"]), {"sonnet"})
        self.assertNotIn("synthetic", json.dumps(result))
        self.assertEqual(result["raw"]["cache_read_input_tokens"], 400)
        self.assertNotIn("secret", json.dumps(result))

    def test_without_logs_is_empty(self) -> None:
        result = costs.baseline(now=time.time(), roots=[])
        self.assertEqual(result["total_weighted"], 0)
        self.assertEqual(result["roles"]["main"]["families"], {})

    def test_model_family(self) -> None:
        self.assertEqual(costs.model_family("claude-opus-5-5"), "opus")
        self.assertEqual(costs.model_family("claude-haiku-5-5"), "haiku")
        self.assertEqual(costs.model_family("gpt-x"), "other")
        self.assertEqual(costs.model_family(None), "unknown")


def run(*argv: str) -> "tuple[int, str]":
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


class BaselineCommandTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = Path(self._tmp.name) / "logs"
        write_logs(self.root, time.time())

    def test_writes_once_and_needs_force_to_overwrite(self) -> None:  # AK27
        with mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root]):
            code, out = run("costs", "--baseline")
            self.assertEqual(code, 0)
            saved = json.loads(paths.baseline_file().read_text())
            self.assertAlmostEqual(saved["roles"]["subagent"]["share"], 0.25)
            self.assertEqual(json.loads(out), saved)

            paths.baseline_file().write_text('{"marker": 1}')
            code, out = run("costs", "--baseline")
            self.assertEqual(code, 1)
            self.assertIn("--force", out)
            self.assertEqual(json.loads(paths.baseline_file().read_text()), {"marker": 1})

            code, _ = run("costs", "--baseline", "--force")
            self.assertEqual(code, 0)
            self.assertIn("roles", json.loads(paths.baseline_file().read_text()))
