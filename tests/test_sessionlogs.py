from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from helpers import TempHomeTestCase  # noqa: F401  (sets sys.path)
from tokentempo.jsonio import read_json, read_jsonl
from tokentempo.sessionlogs import iter_usage


class SessionLogTests(unittest.TestCase):
    def test_reader_yields_model_branch_role_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp) / "proj" / "sess" / "subagents"
            sub.mkdir(parents=True)
            usage = {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 20,
                     "cache_read_input_tokens": 100}
            main = {"timestamp": "2026-11-20T10:05:00Z", "requestId": "r1", "cwd": "/work/app",
                    "gitBranch": "feature-x", "isSidechain": False,
                    "message": {"id": "m1", "model": "claude-opus-5-5", "usage": usage, "content": "secret"}}
            agent = {"timestamp": "2026-11-20T10:06:00Z", "requestId": "r2", "cwd": "/work/app",
                     "gitBranch": "HEAD", "message": {"id": "m2", "model": "claude-sonnet-5-5", "usage": usage}}
            (Path(tmp) / "proj" / "sess.jsonl").write_text(json.dumps(main) + "\n")
            (sub / "agent-a1.jsonl").write_text(json.dumps(agent) + "\n")
            first = list(iter_usage(Path(tmp) / "proj" / "sess.jsonl"))[0]
            second = list(iter_usage(sub / "agent-a1.jsonl"))[0]
            self.assertEqual(first.key, "m1:r1")
            self.assertAlmostEqual(first.weight, 45.0)
            self.assertEqual((first.model, first.branch, first.sidechain, first.project),
                             ("claude-opus-5-5", "feature-x", False, "/work/app"))
            self.assertEqual(first.tokens, {"input_tokens": 10, "output_tokens": 5,
                                            "cache_creation_input_tokens": 20, "cache_read_input_tokens": 100})
            # no isSidechain field, but the file lies under subagents/ -> subagent
            self.assertEqual((second.model, second.branch, second.sidechain), ("claude-sonnet-5-5", "HEAD", True))
            self.assertNotIn("secret", repr(first))

    def test_a_line_nested_too_deeply_is_skipped(self) -> None:
        deep = '{"usage": ' + "[" * 100000 + "]" * 100000 + "}"
        good = {"timestamp": "2026-11-20T10:05:00Z", "requestId": "r1",
                "message": {"id": "m1", "model": "claude-opus-5-5", "usage": {"input_tokens": 1}}}
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "s.jsonl"
            log.write_text(deep + "\n" + json.dumps(good) + "\n")
            self.assertEqual([entry.key for entry in iter_usage(log)], ["m1:r1"])

    def test_other_files_nested_too_deeply_count_as_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent-a1.meta.json"
            path.write_text("[" * 100000)
            self.assertIsNone(read_json(path))
            path.write_text("[" * 100000 + "\n" + '{"a": 1}\n')
            self.assertEqual(read_jsonl(path), [{"a": 1}])


if __name__ == "__main__":
    unittest.main()
