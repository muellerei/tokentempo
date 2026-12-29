"""Shared test helpers."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

DAY = 86400
WEEK = 7 * DAY
# weight per response: 10 + 5 + 20 + 0.1 * 100 = 45
USAGE = {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 100}
SECRET = "geheimer Auftragstext"


DAMAGE_KINDS = ("garbage", "header", "truncated", "pages", "schema")


def save_config(config) -> None:
    """A config.json with every setting written out."""
    from tokentempo import paths
    from tokentempo.jsonio import write_json_atomic
    write_json_atomic(paths.config_file(), config.to_dict())


def damage_history(path: Path, kind: str) -> None:
    """Make the history unreadable, as a failing disk or an interrupted copy would."""
    from tokentempo.store import Store
    path.unlink(missing_ok=True)
    with closing(Store(path).connect()) as conn, conn:
        conn.executemany("INSERT INTO samples (observed_at, window, used_pct, resets_at, source) "
                         "VALUES (?, 'seven_day', 1, 2, 'x')", [(i,) for i in range(2000)])
    damage_file(path, kind)


def damage_file(path: Path, kind: str) -> None:
    """Break an existing history in one of the ways of `DAMAGE_KINDS`."""
    raw = path.read_bytes()
    if kind == "garbage":
        path.write_bytes(b"not a database " * 1000)
    elif kind == "header":
        path.write_bytes(b"\xff" * 100 + raw[100:])
    elif kind == "truncated":
        path.write_bytes(raw[:len(raw) // 2])
    elif kind == "pages":
        path.write_bytes(raw[:2 * 4096] + b"\xa5" * (len(raw) - 2 * 4096))
    elif kind == "schema":
        path.write_bytes(raw[:100] + b"\xa5" * (4096 - 100) + raw[4096:])
    else:
        raise ValueError(kind)


@contextmanager
def locked_history(path: Path):
    """Another process holds the history: nobody else may read or write."""
    with closing(sqlite3.connect(str(path), isolation_level=None)) as conn:
        conn.execute("BEGIN EXCLUSIVE")
        try:
            yield
        finally:
            conn.execute("ROLLBACK")


def shaped_week(resets_at: int, end: float, power: float = 1.0):
    """Samples of a finished week that gains `end` points following (h / 168) ** power."""
    start = resets_at - WEEK
    return [(start + h * 3600, end * (h / 168) ** power, resets_at) for h in range(1, 169)]


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def response(ts: float, msg_id: str, model: str, branch: "str | None" = "feat-a", cwd: str = "/work/app",
             sidechain: bool = False) -> dict:
    """One assistant response of a session log (message content is the SECRET no output may carry)."""
    record = {"timestamp": iso(ts), "requestId": "r-" + msg_id, "cwd": cwd, "isSidechain": sidechain,
              "message": {"id": msg_id, "model": model, "usage": USAGE, "content": SECRET}}
    if branch is not None:
        record["gitBranch"] = branch
    return record


def weekday_profile(hour_of_week: int) -> float:
    """Usage weight for an hour index (window starts Monday 09:00)."""
    absolute = 9 + hour_of_week
    day, hour = divmod(absolute, 24)
    if day >= 7:
        return 0.0
    if day < 5:
        return 1.0 if 9 <= hour <= 18 else 0.4 if 19 <= hour <= 22 else 0.0
    return 0.25 if 10 <= hour <= 17 else 0.0


def synthetic_week(resets_at: int, end_value: float, until: int = None):
    """Hourly samples (observed_at, used_pct, resets_at) following the weekday profile."""
    start = resets_at - WEEK
    weights = [weekday_profile(h) for h in range(168)]
    total = sum(weights)
    samples, cumulative = [], 0.0
    for h, w in enumerate(weights):
        if w == 0:
            continue
        cumulative += w / total * end_value
        ts = start + (h + 1) * 3600
        if until is not None and ts > until:
            break
        samples.append((ts, round(cumulative, 1), resets_at))
    return samples


class TempHomeTestCase(unittest.TestCase):
    """Runs each test with an isolated data directory."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("TOKENTEMPO_HOME")
        os.environ["TOKENTEMPO_HOME"] = self._tmp.name
        # Never scan the real ~/.claude session logs (slow, machine dependent).
        from unittest import mock
        self._no_real_logs = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[])
        self._no_real_logs.start()
        # The shipped periods are dated; with them a result would depend on the day the tests run.
        self._no_periods = mock.patch("tokentempo.metering.ANNOUNCED", ())
        self._no_periods.start()
        # Nor the real settings of Claude Code, which say how long the logs are kept.
        self._no_real_settings = mock.patch("tokentempo.usagehours._settings_file",
                                            return_value=Path(self._tmp.name) / "claude-settings.json")
        self._no_real_settings.start()

    def tearDown(self) -> None:
        self._no_real_settings.stop()
        self._no_periods.stop()
        self._no_real_logs.stop()
        if self._old is None:
            os.environ.pop("TOKENTEMPO_HOME", None)
        else:
            os.environ["TOKENTEMPO_HOME"] = self._old
        self._tmp.cleanup()
