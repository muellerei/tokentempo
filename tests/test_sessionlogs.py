from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from helpers import TempHomeTestCase  # noqa: F401  (sets sys.path)
from tokentempo.sessionlogs import build_history


class SessionLogTests(unittest.TestCase):
    def test_hourly_weights_and_dedupe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "proj").mkdir()
            usage = {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 1000}
            lines = [
                {"type": "user", "timestamp": "2026-11-20T10:00:00Z", "message": {"content": "secret"}},
                {"timestamp": "2026-11-20T10:05:00Z", "requestId": "r1", "message": {"id": "m1", "usage": usage}},
                {"timestamp": "2026-11-20T10:05:01Z", "requestId": "r1", "message": {"id": "m1", "usage": usage}},
                {"timestamp": "2026-11-20T12:30:00Z", "requestId": "r2", "message": {"id": "m2", "usage": usage}},
            ]
            (root / "proj" / "s.jsonl").write_text("\n".join(json.dumps(l) for l in lines) + "\nnot json\n")
            now = 1795600000  # 2026-11-24
            history = build_history(now=now, roots=[root])
            self.assertIsNotNone(history)
            values = history["values"]
            self.assertEqual(sum(1 for v in values if v > 0), 2)   # two active hours
            self.assertAlmostEqual(sum(values), 2 * 250.0)          # duplicate counted once
            self.assertNotIn("secret", json.dumps(history))

    def test_no_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(build_history(roots=[Path(tmp)]))


if __name__ == "__main__":
    unittest.main()
