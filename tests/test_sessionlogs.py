from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import TempHomeTestCase  # noqa: F401  (sets sys.path)
from tokentempo.jsonio import read_json, read_jsonl
from tokentempo import paths, sessionlogs
from tokentempo.sessionlogs import iter_usage

# Taken at import, before any test replaces it.
LOG_ROOTS = sessionlogs.log_roots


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


class LogRootsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "TOKENTEMPO_HOME": str(self.home / "data")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        for name in (".claude", ".config/claude", "kept", "session"):
            (self.home / name / "projects").mkdir(parents=True)

    def roots(self) -> "list[str]":
        return [str(root.relative_to(self.home)) for root in LOG_ROOTS()]

    def remember(self, value: object) -> None:
        (self.home / "data").mkdir(exist_ok=True)
        (self.home / "data" / "install.json").write_text(json.dumps({"claude_config_dir": value}))

    def test_the_variable_counts_while_nothing_is_remembered(self) -> None:
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / "session")
        self.assertEqual(self.roots(), ["session/projects", ".claude/projects", ".config/claude/projects"])

    def test_a_remembered_folder_goes_before_the_variable(self) -> None:
        self.remember(str(self.home / "kept"))
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / "session")
        self.assertEqual(self.roots(), ["kept/projects", ".claude/projects", ".config/claude/projects"])
        self.assertEqual(paths.claude_dir(), self.home / "kept")

    def test_an_unusable_value_is_as_good_as_none(self) -> None:
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / "session")
        for value in (None, "", "kept", "~/kept", 3, ["/x"], "/a\0b"):
            with self.subTest(value=value):
                self.remember(value)
                self.assertEqual(paths.claude_dir(), self.home / "session")
        for content in ("{broken", "[1]"):
            with self.subTest(content=content):
                (self.home / "data" / "install.json").write_text(content)
                self.assertEqual(paths.claude_dir(), self.home / "session")


    def test_a_folder_that_may_not_be_read_drops_out_without_an_error(self) -> None:
        self.remember(str(self.home / "kept"))
        for name in ("kept", ".claude"):
            (self.home / name / "projects" / "p").mkdir(parents=True)
            (self.home / name / "projects" / "p" / "s.jsonl").write_text("{}\n")
        kept = self.home / "kept"
        for locked, mode in ((kept, 0), (kept / "projects", 0), (kept / "projects" / "p", 0),
                             (kept / "projects", 0o400), (kept / "projects", 0o100)):
            with self.subTest(locked=str(locked.relative_to(self.home)), mode=oct(mode)):
                locked.chmod(mode)
                try:
                    found = list(sessionlogs.iter_log_files(LOG_ROOTS(), 0))
                finally:
                    locked.chmod(0o755)
                self.assertEqual([str(f.relative_to(self.home)) for f in found], [".claude/projects/p/s.jsonl"])


if __name__ == "__main__":
    unittest.main()
