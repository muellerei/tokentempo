from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from helpers import (DAMAGE_KINDS, DAY, TempHomeTestCase, WEEK, damage_file, damage_history, locked_history,
                     response, synthetic_week)
from test_costs import write_lines, write_meta
from tokentempo import app, historycopy, ownentries, usagehours, costs, forecasts, guardstats, locking, mcp, metering, paths, sessionlogs
from tokentempo.config import Config, load_config
from tokentempo.forecast import HISTORY_DAYS
from tokentempo.i18n import Translator
from tokentempo.jsonio import write_json_atomic
from tokentempo.model import Snapshot, Window
from tokentempo.sources import RateLimitedError
from tokentempo.store import Store


def statusline_payload(used: float, resets: int) -> str:
    return json.dumps({"model": {"id": "x"}, "rate_limits": {"seven_day": {"used_percentage": used, "resets_at": resets}}})


class StatuslineHookTests(TempHomeTestCase):
    def test_writes_state_and_prints_status(self) -> None:
        now = time.time()
        out = app.handle_statusline(statusline_payload(40, int(now + WEEK / 2)), Config(language="de"), now)
        self.assertIn("40 %", out)
        self.assertIn("▸ 80 %", out)
        self.assertIn("↗", out)
        self.assertTrue(paths.state_file().exists())

    def test_invalid_input_never_raises(self) -> None:
        self.assertEqual(app.handle_statusline("not json", Config()), "")
        self.assertEqual(app.handle_statusline("", Config()), "")

    def test_chained_command(self) -> None:
        out = app.handle_statusline(statusline_payload(10, int(time.time() + WEEK)),
                                    Config(chain_statusline_command="echo chained"))
        self.assertEqual(out, "chained")

    def test_idle_statusline_adds_no_rows(self) -> None:
        now = time.time()
        payload = statusline_payload(40, int(now + WEEK / 2))
        for i in range(5):
            app.handle_statusline(payload, Config(), now + i * 60)
        self.assertEqual(len(Store(paths.database_file()).samples("seven_day")), 1)


    def test_expired_reading_cannot_overwrite_the_new_week(self) -> None:
        now = time.time()
        resets = int(now + WEEK - 3600)
        config = Config(language="en")
        app.handle_statusline(statusline_payload(3, resets), config, now)
        app.handle_statusline(statusline_payload(80, int(now - 3600)), config, now + 60)   # idle session, old week
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 3)
        out = app.handle_statusline(statusline_payload(4, resets), config, now + 120)
        self.assertNotIn("brake", out)
        forecast = json.loads(app.export_json(config, now + 120, costs=False))["week"]

        paths.state_file().unlink()
        paths.database_file().unlink()
        app.handle_statusline(statusline_payload(3, resets), config, now)
        app.handle_statusline(statusline_payload(4, resets), config, now + 120)
        reference = json.loads(app.export_json(config, now + 120, costs=False))["week"]
        self.assertEqual((forecast["status"], forecast["point"]), (reference["status"], reference["point"]))
        self.assertNotIn(80.0, [s[1] for s in Store(paths.database_file()).samples("seven_day")])

    def test_idle_session_cannot_lower_the_value(self) -> None:
        now = time.time()
        resets = int(now + WEEK / 2)
        app.handle_statusline(statusline_payload(45, resets), Config(), now)
        app.handle_statusline(statusline_payload(44, resets), Config(), now + 30)   # idle session, older value
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 45)
        app.handle_statusline(statusline_payload(46, resets), Config(), now + 60)
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 46)

    def test_new_window_and_confirmed_early_reset_are_accepted(self) -> None:
        now = time.time()
        resets = int(now + WEEK / 2)
        app.handle_statusline(statusline_payload(60, resets), Config(), now)
        app.handle_statusline(statusline_payload(2, resets + WEEK), Config(), now + 10)    # next window
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 2)
        app.handle_statusline(statusline_payload(50, resets + WEEK), Config(), now + 20)
        app.handle_statusline(statusline_payload(3, resets + WEEK), Config(), now + 30)    # large drop, unconfirmed
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 50)
        app.handle_statusline(statusline_payload(3, resets + WEEK), Config(), now + 120)   # confirmed
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 3)


class UnreadableHistoryTests(TempHomeTestCase):
    """The stored percentages are lost to the display, never the display itself."""

    def outputs(self, now: float):
        payload = statusline_payload(40, int(now + WEEK / 2))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            line = app.handle_statusline(payload, Config(language="en"), now)
            data = json.loads(app.export_json(Config(language="en"), now, costs=False))
            forecasts.current_rhythm(now, Config())
        return line, data, err.getvalue()

    def test_a_damaged_history_still_shows_the_forecast(self) -> None:
        now = time.time()
        for kind in DAMAGE_KINDS:
            with self.subTest(kind):
                damage_history(paths.database_file(), kind)
                line, data, err = self.outputs(now)
                self.assertIn("40 %", line)
                self.assertEqual(data["week"]["used"], 40)
                self.assertIn("could not read the history", err)

    def test_a_locked_history_still_shows_the_forecast(self) -> None:
        Store(paths.database_file()).connect().close()
        with locked_history(paths.database_file()), mock.patch.object(forecasts, "DISPLAY_WAIT_SECONDS", 0.05):
            line, data, _ = self.outputs(time.time())
        self.assertIn("40 %", line)
        self.assertEqual(data["week"]["used"], 40)

    def test_the_statusline_does_not_wait_long_for_a_lock(self) -> None:
        Store(paths.database_file()).connect().close()
        now = time.time()
        with locked_history(paths.database_file()), contextlib.redirect_stderr(io.StringIO()):
            started = time.monotonic()
            line = app.handle_statusline(statusline_payload(40, int(now + WEEK / 2)), Config(language="en"), now)
        # Three accesses of 1 second each; a single one with the collector's wait would make it 7.
        self.assertLess(time.monotonic() - started, 6)
        self.assertIn("40 %", line)

    def test_the_bench_never_runs_without_the_stored_values(self) -> None:
        damage_history(paths.database_file(), "garbage")
        now = time.time()
        with self.assertRaises(sqlite3.Error):
            app.benchmark_data(now)
        state: dict = {}
        app._run_bench(state, now, run=lambda *a: {"bench_version": 1})
        self.assertFalse(paths.benchmark_file().exists())
        self.assertIn("bench_error", state)


class HistoryCopyInCollectTests(TempHomeTestCase):
    """The copy follows the collection, the healing goes before it, and neither can stop it."""

    def collect(self, now: float) -> str:
        with contextlib.redirect_stderr(io.StringIO()) as self.err:
            return app.collect(config=Config(), now=now)

    def test_a_collection_copies_and_a_later_one_heals(self) -> None:
        now = time.time()
        self.collect(now)
        self.assertTrue(paths.history_copy_file().exists())
        damage_file(paths.database_file(), "garbage")
        self.collect(now + 3600)
        self.assertFalse(app.usagehours.names_stored())
        state = json.loads(paths.collector_state_file().read_text())
        self.assertEqual(state["history_restored"], {"at": int(now + 3600), "from_copy": True})
        self.assertNotIn("bootstrap_error", state)
        self.assertEqual(state["last_run"], now + 3600)

    def test_bootstrap_heals_too(self) -> None:
        now = time.time()
        app.bootstrap(now=now)
        damage_file(paths.database_file(), "garbage")
        with contextlib.redirect_stderr(io.StringIO()):
            app.bootstrap(now=now)
        self.assertIn("history_restored", json.loads(paths.collector_state_file().read_text()))

    def test_a_note_written_meanwhile_survives_the_end_of_the_run(self) -> None:
        def note(*args, **kwargs):
            write_json_atomic(paths.collector_state_file(), {"history_restored": {"at": 1, "from_copy": True}})

        with mock.patch.object(app, "read_shared_cache", note):
            self.collect(time.time())
        state = json.loads(paths.collector_state_file().read_text())
        self.assertEqual(state["history_restored"], {"at": 1, "from_copy": True})
        self.assertIn("last_outcome", state)

    def test_a_failing_copy_or_healing_does_not_stop_the_run(self) -> None:
        now = time.time()
        with mock.patch.object(historycopy, "write_copy", side_effect=OSError("disk full")):
            outcome = self.collect(now)
        self.assertIn("could not copy the history: disk full", self.err.getvalue())
        state = json.loads(paths.collector_state_file().read_text())
        self.assertEqual(state["last_outcome"], outcome)
        self.assertNotIn("bootstrap_error", state)
        with mock.patch.object(historycopy, "_heal", side_effect=RuntimeError("boom")):
            self.assertEqual(self.collect(now + 3600), outcome)


class CollectorTests(TempHomeTestCase):
    def _state(self, age: float, now: float) -> None:
        snap = Snapshot(int(now - age), "statusline", {"seven_day": Window("seven_day", 30, int(now + WEEK / 2))})
        app.save_snapshot(snap, None)

    def test_fresh_data_needs_no_request(self) -> None:
        now = time.time()
        self._state(60, now)
        with mock.patch.object(app, "fetch_usage") as fetch:
            self.assertEqual(app.collect(config=Config(api_fallback=True, api_crosscheck=False), now=now), "fresh")
            fetch.assert_not_called()

    def test_crosscheck_keeps_the_higher_endpoint_value(self) -> None:
        now = time.time()
        self._state(60, now)   # fresh statusline value: 30 %
        precise = Snapshot(int(now), "api", {"seven_day": Window("seven_day", 30.6, int(now + WEEK / 2))})
        with mock.patch.object(app, "read_credentials", return_value={"accessToken": "x"}), \
             mock.patch.object(app, "mac_idle_seconds", return_value=0), \
             mock.patch.object(app, "fetch_usage", return_value=precise):
            self.assertEqual(app.collect(config=Config(api_fallback=True), now=now), "changed")
        self.assertAlmostEqual(app.load_snapshot().windows["seven_day"].used_pct, 30.6)
        # A later, lagging statusline reading cannot lower it again.
        app.handle_statusline(statusline_payload(30, int(now + WEEK / 2)), Config(), now + 60)
        self.assertAlmostEqual(app.load_snapshot().windows["seven_day"].used_pct, 30.6)

    def _shared_cache(self, used: float, resets: int, mtime: float) -> str:
        import os
        path = paths.data_dir() / "other-tool-cache.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"seven_day": {"utilization": used,
                                                  "resets_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(resets))}}))
        os.utime(path, (mtime, mtime))
        return str(path)

    def test_fresh_shared_cache_replaces_endpoint_crosscheck(self) -> None:
        now = time.time()
        self._state(600, now)   # statusline: 30 %
        cache = self._shared_cache(30.6, int(now + WEEK / 2), now - 60)
        config = Config(api_fallback=True, shared_caches=[cache])
        with mock.patch.object(app, "fetch_usage") as fetch:
            self.assertEqual(app.collect(config=config, now=now), "fresh-shared-cache")
            fetch.assert_not_called()
        snap = app.load_snapshot()
        self.assertAlmostEqual(snap.windows["seven_day"].used_pct, 30.6)
        self.assertEqual(snap.source, "shared-cache")

    def test_shared_cache_cannot_lower_and_stale_cache_is_ignored(self) -> None:
        now = time.time()
        self._state(60, now)
        lower = self._shared_cache(25, int(now + WEEK / 2), now - 10)
        with mock.patch.object(app, "fetch_usage") as fetch:
            app.collect(config=Config(shared_caches=[lower]), now=now, force=True)
            fetch.assert_not_called()
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 30)
        self._state(7200, now + 1)
        old = self._shared_cache(40, int(now + WEEK / 2), now - 7200)
        with mock.patch.object(app, "mac_idle_seconds", return_value=0):
            self.assertNotIn("fresh", app.collect(config=Config(shared_caches=[old]), now=now + 1, force=True))
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 30)

    def test_fallback_disabled_by_default(self) -> None:
        now = time.time()
        self._state(7200, now)
        with mock.patch.object(app, "fetch_usage") as fetch:
            self.assertEqual(app.collect(config=Config(), now=now), "stale-no-fallback")
            fetch.assert_not_called()

    def test_backoff_and_rate_limit(self) -> None:
        now = time.time()
        self._state(7200, now)
        config = Config(api_fallback=True)
        unchanged = Snapshot(int(now), "api", {"seven_day": Window("seven_day", 30, int(now + WEEK / 2))})
        with mock.patch.object(app, "read_credentials", return_value={"accessToken": "x"}), \
             mock.patch.object(app, "mac_idle_seconds", return_value=0), \
             mock.patch.object(app, "fetch_usage", return_value=unchanged):
            self.assertEqual(app.collect(config=config, now=now), "unchanged")
            self.assertEqual(app.collect(config=config, now=now + 60), "waiting")
        state = json.loads(paths.collector_state_file().read_text())
        self.assertEqual(state["interval"], 30 * 60)
        self._state(7200, now + 4000)
        with mock.patch.object(app, "read_credentials", return_value={"accessToken": "x"}), \
             mock.patch.object(app, "mac_idle_seconds", return_value=0), \
             mock.patch.object(app, "fetch_usage", side_effect=RateLimitedError()):
            self.assertEqual(app.collect(config=config, now=now + 4000), "rate-limited")
        state = json.loads(paths.collector_state_file().read_text())
        self.assertGreaterEqual(state["interval"], 3600)

    def test_old_probe_keys_are_dropped_from_the_collector_state(self) -> None:
        now = time.time()
        self._state(7200, now)
        paths.collector_state_file().write_text(json.dumps(
            {"last_probe_at": 1, "probe_error": "x", "probe_disabled": "cost", "interval": 900}))
        with mock.patch.object(app, "mac_idle_seconds", return_value=0):
            self.assertEqual(app.collect(config=Config(), now=now), "stale-no-fallback")
        state = json.loads(paths.collector_state_file().read_text())
        for key in ("last_probe_at", "probe_error", "probe_disabled"):
            self.assertNotIn(key, state)
        self.assertEqual(state["last_outcome"], "stale-no-fallback")

    def test_old_config_with_probe_keys_still_loads(self) -> None:
        from tokentempo.config import load_config
        paths.config_file().write_text(json.dumps({"usage_probe": True, "probe_min_minutes": 60, "bar_mode": "full"}))
        config = load_config()
        self.assertEqual(config.bar_mode, "full")
        self.assertFalse(hasattr(config, "usage_probe"))
        with self.assertRaises(SystemExit):
            app.set_config("usage_probe", "off")

    def test_a_saved_quiet_bar_mode_falls_back_to_compact(self) -> None:
        from tokentempo.config import load_config
        paths.config_file().write_text(json.dumps({"bar_mode": "quiet"}))
        self.assertEqual(load_config().bar_mode, "compact")

    def test_idle_mac_is_not_polled(self) -> None:
        now = time.time()
        self._state(7200, now)
        with mock.patch.object(app, "mac_idle_seconds", return_value=3 * 3600), \
             mock.patch.object(app, "fetch_usage") as fetch:
            self.assertEqual(app.collect(config=Config(api_fallback=True), now=now), "idle")
            fetch.assert_not_called()


class BenchRunTests(TempHomeTestCase):
    """The daily bench inside collect: once a day, the day written first, no failure stops a cycle."""

    NOW = 1_800_000_000

    def state(self) -> dict:
        return json.loads(paths.collector_state_file().read_text())

    class Clock:
        def __init__(self, *ticks: float) -> None:
            self.ticks = list(ticks)

        def __call__(self) -> float:
            return self.ticks.pop(0)

    def test_two_runs_on_the_same_day_call_run_once(self) -> None:
        calls = []
        state: dict = {}
        for now in (self.NOW, self.NOW + 600):
            app._run_bench(state, now, clock=self.Clock(0, 1), run=lambda *a: calls.append(a) or {"bench_version": 1})
        self.assertEqual(len(calls), 1)
        self.assertTrue(paths.benchmark_file().exists())
        self.assertEqual(self.state()["bench_day"], time.strftime("%Y-%m-%d", time.localtime(self.NOW)))

    def test_the_daily_run_and_the_command_get_the_announced_periods(self) -> None:
        periods = (metering.Period(int(self.NOW) // 3600 * 3600, int(self.NOW) // 3600 * 3600 + 3600, 0.5),)
        with mock.patch.object(metering, "ANNOUNCED", periods), \
             mock.patch.object(app.benchmark, "run", return_value={"bench_version": 1}) as bench:
            app._run_bench({}, self.NOW, clock=self.Clock(0, 1))
            app.benchmark_data(self.NOW)
        self.assertEqual([call.args[3:] for call in bench.call_args_list], [(periods,), (periods,)])

    def test_a_changed_list_is_benched_again_the_same_day(self) -> None:
        calls = []

        def run(samples, log_hours, now, periods):
            calls.append(periods)
            return {"bench_version": 1}

        def cancelled(*args):
            raise SystemExit(1)

        old = (metering.Period(3600, 7200, 0.5),)
        new = old + (metering.Period(10800, 14400, 0.5),)
        app._run_bench({}, self.NOW, clock=self.Clock(0, 1), run=run)     # state without `bench_periods`: empty
        for periods, expected in (((), 1), (old, 2), (old, 2), (new, 3)):
            with mock.patch.object(metering, "ANNOUNCED", periods):
                app._run_bench(self.state(), self.NOW + 60, clock=self.Clock(0, 1), run=run)
            self.assertEqual(len(calls), expected)
        self.assertEqual(self.state()["bench_periods"],
                         [{"start": 3600, "end": 7200, "factor": 0.5}, {"start": 10800, "end": 14400, "factor": 0.5}])
        with self.assertRaises(SystemExit):     # like the day, the periods are written before the run
            app._run_bench(self.state(), self.NOW + 120, clock=self.Clock(0), run=cancelled)
        self.assertEqual(self.state()["bench_periods"], [])

    def test_the_collector_writes_benchmark_json_in_the_data_folder(self) -> None:
        app._run_bench({}, self.NOW, clock=self.Clock(0, 1), run=lambda *a: {"bench_version": 1})
        self.assertEqual(json.loads((paths.data_dir() / "benchmark.json").read_text()), {"bench_version": 1})

    def test_an_error_is_noted_and_not_tried_again_that_day(self) -> None:
        def boom(*args):
            raise ValueError("kaputt")
        state: dict = {}
        app._run_bench(state, self.NOW, clock=self.Clock(0, 1), run=boom)
        self.assertEqual(self.state()["bench_error"], "kaputt")
        self.assertFalse(paths.benchmark_file().exists())
        calls = []
        app._run_bench(state, self.NOW + 60, clock=self.Clock(0, 1), run=lambda *a: calls.append(a) or {})
        self.assertEqual(calls, [])

    def test_a_slow_run_is_discarded(self) -> None:
        state: dict = {}
        app._run_bench(state, self.NOW, clock=self.Clock(0, 6.4), run=lambda *a: {"bench_version": 1})
        self.assertFalse(paths.benchmark_file().exists())
        self.assertEqual(self.state()["bench_slow"], 6.4)

    def test_the_day_is_written_before_the_run(self) -> None:
        def cancelled(*args):
            raise SystemExit(1)
        with self.assertRaises(SystemExit):
            app._run_bench({}, self.NOW, clock=self.Clock(0), run=cancelled)
        self.assertEqual(self.state()["bench_day"], time.strftime("%Y-%m-%d", time.localtime(self.NOW)))

    def test_a_good_run_clears_an_old_error(self) -> None:
        state = {"bench_error": "alt", "bench_slow": 7.0, "bench_day": "2000-01-01"}
        app._run_bench(state, self.NOW, clock=self.Clock(0, 1), run=lambda *a: {"bench_version": 1})
        self.assertNotIn("bench_error", self.state())
        self.assertNotIn("bench_slow", self.state())

    def test_a_write_error_never_leaves_the_bench_and_skips_the_run(self) -> None:
        calls = []
        with mock.patch.object(app, "write_json_atomic", side_effect=OSError("disk full")):
            app._run_bench({}, self.NOW, clock=self.Clock(0, 1), run=lambda *a: calls.append(a) or {})
        self.assertEqual(calls, [])

    def test_a_write_error_after_the_run_is_swallowed(self) -> None:
        writes = []

        def write(path, data):
            writes.append(path)
            if len(writes) > 1:
                raise OSError("disk full")
        with mock.patch.object(app, "write_json_atomic", side_effect=write):
            app._run_bench({}, self.NOW, clock=self.Clock(0, 1), run=lambda *a: {"bench_version": 1})
        self.assertEqual(len(writes), 2)

    def test_collect_runs_the_bench_after_the_budget_and_keeps_all_state_together(self) -> None:
        snap = Snapshot(int(self.NOW - 60), "statusline", {"seven_day": Window("seven_day", 30, int(self.NOW + WEEK / 2))})
        app.save_snapshot(snap, None)
        with mock.patch.object(app.benchmark, "run", return_value={"bench_version": 1}) as bench:
            self.assertEqual(app.collect(config=Config(), now=self.NOW), "fresh")
            self.assertEqual(bench.call_count, 1)
            app.collect(config=Config(), now=self.NOW + 60, force=True)
            self.assertEqual(bench.call_count, 1)
        state = self.state()
        for key in ("interval", "next_poll_at", "bench_day"):
            self.assertIn(key, state)
        self.assertTrue(paths.benchmark_file().exists())

    def test_waiting_starts_no_bench(self) -> None:
        write_json_atomic(paths.collector_state_file(), {"next_poll_at": self.NOW + 1000, "bench_day": "2000-01-01"})
        with mock.patch.object(app.benchmark, "run") as bench:
            self.assertEqual(app.collect(config=Config(), now=self.NOW), "waiting")
            bench.assert_not_called()


class HarvestInCollectTests(TempHomeTestCase):
    NOW = 1_795_600_000.0

    def snapshot(self) -> None:
        app.save_snapshot(Snapshot(int(self.NOW - 60), "statusline",
                                   {"seven_day": Window("seven_day", 30, int(self.NOW + WEEK / 2))}, "Max 5x"), None)

    def test_the_percent_values_and_the_budget_are_stored_before_and_survive_a_failure(self) -> None:
        self.snapshot()
        seen = []

        def failing(*args, **kw):
            seen.append((paths.budget_file().exists(), paths.collector_state_file().exists()))
            raise RuntimeError("broken")

        with mock.patch.object(usagehours, "unique_usage", failing):
            self.assertEqual(app.collect(config=Config(), now=self.NOW), "fresh")
        self.assertEqual(seen, [(True, True)])
        state = json.loads(paths.collector_state_file().read_text())
        self.assertEqual((state["bootstrap_error"], state["last_outcome"]), ("broken", "fresh"))

    def test_force_leaves_a_long_backlog_to_the_background(self) -> None:
        self.snapshot()
        with mock.patch.object(app.usagehours, "harvest", wraps=usagehours.harvest) as harvest:
            app.collect(config=Config(), now=self.NOW, force=True)
            app.collect(config=Config(), now=self.NOW + 3600)
        self.assertEqual([(c.kwargs["backlog"], c.kwargs["plan"]) for c in harvest.call_args_list],
                         [(False, "Max 5x"), (True, "Max 5x")])

    def test_it_runs_after_waiting_and_after_a_failure_of_the_first_part(self) -> None:
        write_json_atomic(paths.collector_state_file(), {"next_poll_at": self.NOW + 1000})
        with mock.patch.object(app.usagehours, "harvest") as harvest:
            self.assertEqual(app.collect(config=Config(), now=self.NOW), "waiting")
            self.assertEqual(harvest.call_count, 1)
            with mock.patch.object(app, "load_snapshot", side_effect=[KeyError("x"), None]), \
                    self.assertRaises(KeyError):
                app.collect(config=Config(), now=self.NOW, force=True)
            self.assertEqual(harvest.call_count, 2)


class SeriesInCollectTests(TempHomeTestCase):
    NOW = 1_795_600_000.0
    HOUR = 3600

    def setUp(self) -> None:
        super().setUp()
        self._logs = tempfile.TemporaryDirectory()
        self.root = Path(self._logs.name)
        patch = mock.patch.object(sessionlogs, "log_roots", return_value=[self.root])
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self._logs.cleanup)

    def log(self, *records: dict) -> None:
        (self.root / "s.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))

    def series(self) -> dict:
        return json.loads(paths.session_history_file().read_text())

    def state(self) -> dict:
        return json.loads(paths.collector_state_file().read_text())

    def test_the_series_comes_from_the_table_also_after_five_own_weeks(self) -> None:
        store = Store(paths.database_file())
        for k in range(1, 7):
            for ts, used, r in synthetic_week(int(self.NOW + 3 * DAY) - k * WEEK, 70):
                store.record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, r)}))
        self.log(response(self.NOW - self.HOUR, "a", "claude-opus-5-5"))
        app.collect(config=Config(), now=self.NOW)
        self.assertEqual(sum(self.series()["values"]), 45.0)

    def test_collecting_clears_an_old_error_after_waiting_and_keeps_that_of_this_run(self) -> None:
        self.log(response(self.NOW - self.HOUR, "a", "claude-opus-5-5"))
        write_json_atomic(paths.collector_state_file(), {"next_poll_at": self.NOW + 1000, "bootstrap_error": "old"})
        self.assertEqual(app.collect(config=Config(), now=self.NOW), "waiting")
        self.assertNotIn("bootstrap_error", self.state())
        with mock.patch.object(usagehours, "_write_history", side_effect=OSError("disk full")):
            app.collect(config=Config(), now=self.NOW + 3600)
        self.assertEqual(self.state()["bootstrap_error"], "disk full")

    def test_bootstrap_collects_through_the_table(self) -> None:
        self.assertEqual(app.bootstrap(now=self.NOW), "no-session-logs")
        self.log(response(self.NOW + 60, "a", "claude-opus-5-5"))
        self.assertEqual(app.bootstrap(now=self.NOW + 3600), "collected")
        self.assertEqual(app.bootstrap(now=self.NOW + 3660), "cached")
        self.assertEqual(sum(self.series()["values"]), 45.0)

    def test_bootstrap_force_reads_everything_again_and_shrinks_no_hour(self) -> None:
        old, young = response(self.NOW - 50 * self.HOUR, "a", "claude-opus-5-5"), response(self.NOW - self.HOUR, "b",
                                                                                     "claude-opus-5-5")
        self.log(young)
        self.assertEqual(app.bootstrap(now=self.NOW), "collected")
        self.log(old)  # arrives late, and the log of the other response is gone
        self.assertEqual(app.bootstrap(now=self.NOW + 60), "cached")
        self.assertEqual(app.bootstrap(force=True, now=self.NOW + 60), "collected")
        self.assertEqual(sum(self.series()["values"]), 90.0)

    def test_bootstrap_takes_a_backlog_and_reports_a_busy_or_failed_run(self) -> None:
        self.log(response(self.NOW - self.HOUR, "a", "claude-opus-5-5"))
        with mock.patch.object(app.usagehours, "harvest", return_value="busy") as harvest:
            self.assertEqual(app.bootstrap(now=self.NOW), "busy")
        self.assertTrue(harvest.call_args.kwargs["backlog"])
        with mock.patch.object(usagehours, "unique_usage", side_effect=RuntimeError("broken")):
            self.assertEqual(app.bootstrap(now=self.NOW), "failed")


class ConfigCommandTests(TempHomeTestCase):
    def test_list_setting_from_command_line(self) -> None:
        from tokentempo.config import load_config
        app.set_config("shared_caches", "/a.json, ~/b.json")
        self.assertEqual(load_config().shared_caches, ["/a.json", "~/b.json"])
        app.set_config("shared_caches", "none")
        self.assertEqual(load_config().shared_caches, [])

    def test_float_setting_from_command_line(self) -> None:
        from tokentempo.config import load_config
        app.set_config("agent_min_confidence", "0.7")
        self.assertEqual(load_config().agent_min_confidence, 0.7)
        for bad in ("1.5", "abc", "-0.1"):
            with self.assertRaises(SystemExit):
                app.set_config("agent_min_confidence", bad)
        self.assertEqual(load_config().agent_min_confidence, 0.7)

    def test_float_setting_in_file_is_range_checked(self) -> None:
        from tokentempo.config import load_config
        from tokentempo.jsonio import write_json_atomic
        write_json_atomic(paths.config_file(), {"agent_min_confidence": 2.0, "agent_max_accuracy_error": 7})
        config = load_config()
        self.assertEqual(config.agent_min_confidence, 0.5)
        self.assertEqual(config.agent_max_accuracy_error, 7.0)

    def test_every_float_setting_has_a_range(self) -> None:
        from dataclasses import fields
        from tokentempo.config import FLOAT_RANGES
        floats = {f.name for f in fields(Config) if isinstance(getattr(Config(), f.name), float)}
        self.assertEqual(floats, set(FLOAT_RANGES))

    def test_int_setting_must_be_positive(self) -> None:
        for bad in ("0", "-1", "abc"):
            with self.assertRaises(SystemExit):
                app.set_config("agent_parallel_threshold", bad)

    def test_agent_files_live_in_the_data_dir(self) -> None:
        self.assertEqual(paths.budget_file().parent, paths.data_dir())
        self.assertEqual(paths.guard_log_file().name, "guard-log.jsonl")

    def test_agent_settings_defaults(self) -> None:
        config = Config()
        self.assertTrue(config.agent_guard_enabled)
        self.assertEqual(config.agent_parallel_threshold, 2)
        self.assertEqual(config.agent_min_confidence, 0.5)
        self.assertEqual(config.agent_max_accuracy_error, 10.0)
        self.assertTrue(config.statusline_warning)


class OutputTests(TempHomeTestCase):
    def test_json_export(self) -> None:
        now = time.time()
        app.save_snapshot(Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 40, int(now + WEEK / 2))}), None)
        data = json.loads(app.export_json(Config(), now))
        self.assertEqual(data["week"]["status"], "room")
        self.assertAlmostEqual(data["week"]["point"], 80, delta=0.5)
        self.assertIsNone(data["five"])
        self.assertEqual(json.loads(app.export_json(Config(), now))["snapshot"]["source"], "statusline")

    def test_json_names_the_age_from_which_the_age_is_shown(self) -> None:
        """One source for the limit: the statusline and the app show an age from the same moment."""
        now = time.time()
        app.save_snapshot(Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 40, int(now + WEEK / 2))}), None)
        for minutes in (30, 45):
            config = Config(stale_after_minutes=minutes)
            limit = json.loads(app.export_json(config, now))["snapshot"]["age_shown_after"]
            self.assertEqual(limit, minutes * 60 * 2)
            snapshot = app.load_snapshot()
            t = Translator("en")
            self.assertNotIn("(", app.menu_title(t, snapshot, config, snapshot.observed_at + limit))
            self.assertIn("(", app.menu_title(t, snapshot, config, snapshot.observed_at + limit + 1))

    def test_json_factor_is_null_while_the_week_is_early(self) -> None:
        now = time.time()
        app.save_snapshot(Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 40, int(now + WEEK * 0.99))}), None)
        week = json.loads(app.export_json(Config(), now))["week"]
        self.assertEqual(week["status"], "early")
        self.assertIsNone(week["factor"])
        self.assertIsNotNone(week["point"])

    def test_json_carries_typical_now_estimated(self) -> None:
        now = time.time()
        app.save_snapshot(Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 40, int(now + WEEK / 2))}), None)
        week = json.loads(app.export_json(Config(), now))["week"]
        self.assertIs(week["typical_now_estimated"], False)

    def test_json_carries_typical_weeks_with_typical_now(self) -> None:
        now = time.time()
        app.save_snapshot(Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 40, int(now + WEEK / 2)),
                                                            "five_hour": Window("five_hour", 20, int(now + 3600))}), None)
        data = json.loads(app.export_json(Config(), now))
        self.assertIn("typical_weeks", data["week"])
        self.assertIn("typical_weeks", data["five"])
        self.assertEqual(data["week"]["typical_weeks"] is None, data["week"]["typical_now"] is None)
        self.assertIsNone(data["five"]["typical_weeks"])

    def test_json_without_data(self) -> None:
        self.assertIsNone(json.loads(app.export_json(Config()))["week"])


class CollectNamesOutputTests(TempHomeTestCase):
    def test_json_names_the_switch(self) -> None:
        self.assertIs(json.loads(app.export_json(Config()))["collect_names"], True)
        app.set_config("collect_names", "off")
        self.assertIs(json.loads(app.export_json())["collect_names"], False)

    def test_json_says_whether_names_are_stored(self) -> None:
        def stored() -> object:
            return json.loads(app.export_json(Config()))["names_stored"]

        self.assertIs(stored(), False)
        with closing(usagehours._open()) as conn:
            conn.execute("INSERT INTO usage_hours (hour, branch) VALUES (0, 1)")
        self.assertIs(stored(), True)
        with mock.patch.object(app.usagehours, "names_stored", return_value=None):
            self.assertIsNone(stored())


class SetupNamesNoteTests(TempHomeTestCase):
    """`setup` says once that names are stored, unless they are not."""

    def lines(self, language: str, collect_names: bool = True) -> "list[str]":
        from tokentempo import installer
        from tokentempo.config import save_config
        save_config(Config(language=language, collect_names=collect_names))
        result = installer.Result([installer.Line("copy", "ok")])
        with mock.patch.object(installer, "setup", return_value=result):
            return [line.text for line in app.setup().lines]

    def test_one_line_in_both_languages(self) -> None:
        for language, word in (("de", "400 Tage"), ("en", "400 days")):
            found = [text for text in self.lines(language) if word in text]
            self.assertEqual(len(found), 1, language)
            self.assertIn("config collect_names off", found[0])

    def test_no_line_when_switched_off(self) -> None:
        self.assertEqual(self.lines("en", collect_names=False), ["copy: ok"])

    def test_a_dry_run_in_an_empty_home_creates_no_data_folder(self) -> None:
        from tokentempo import installer
        missing = Path(self._tmp.name) / "none"
        with mock.patch.dict(os.environ, {"TOKENTEMPO_HOME": str(missing)}), \
                mock.patch.object(installer, "setup", return_value=installer.Result([])):
            self.assertEqual(len(app.setup(dry_run=True).lines), 1)
        self.assertFalse(missing.exists())


CLI_DOC = Path(__file__).resolve().parent.parent / "docs" / "cli.md"
# Objects with changing keys (or with sub-fields the doc describes only in prose) count as one field: their parent.
# In `json` that holds for `costs` and `guard_stats`, which have their own sections and tests.
MAPS = {"json": ("costs", "guard_stats", "costs_previous", "guard_stats_previous"), "guard_stats": ("decisions", "families", "levels", "decision_by_family"),
        "costs": ("raw", "families", "main", "subagent", "filter", "features[].raw", "features[].main",
                  "features[].subagent", "roles[].raw", "roles[].levels", "roles[].requested")}


def doc_section(heading: str, end: str) -> str:
    text = CLI_DOC.read_text(encoding="utf-8")
    match = re.search(r"^## `%s`.*?(?=%s)" % (re.escape(heading), end), text, re.S | re.M)
    assert match, f"docs/cli.md has no section `{heading}`"
    return match.group(0)


def documented_fields(section: str) -> "set[str]":
    """First column of the tables of a section of docs/cli.md.

    Short forms resolve like in prose: `features[].project`, `raw` and `.main` in one cell are three fields of
    `features[]`; `families.<familie>` is the map `families`; a trailing `[]` names the list itself.
    """
    names = set()
    for cell in re.findall(r"^\| (`[^|]+) \|", section, re.M):
        prefix = ""
        for number, name in enumerate(re.findall(r"`([^`]+)`", cell)):
            name = re.sub(r"\.<[^>]+>$", "", name)
            if number == 0 and "[]." in name:
                prefix = name[:name.index("[].") + 3]
            elif prefix and name.startswith("."):
                name = prefix + name[1:]
            elif prefix and "." not in name and "[" not in name:
                name = prefix + name
            names.add(name)
    return names


def exported_fields(data: dict, maps: "tuple[str, ...]" = (), prefix: str = "") -> "set[str]":
    """Dotted names of every key; objects are fields too, lists of objects go through their first entry
    (`features[].project`), maps (see MAPS) have no sub-fields."""
    names = set()
    for key, value in data.items():
        name = prefix + key
        if isinstance(value, list) and value and isinstance(value[0], dict):
            names.add(name + "[]")
            names |= exported_fields(value[0], maps, name + "[].")
            continue
        names.add(name)
        if isinstance(value, dict) and name not in maps:
            names |= exported_fields(value, maps, name + ".")
    return names


class AppTextsTests(unittest.TestCase):
    def test_the_weight_in_the_note_is_the_one_the_costs_use(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "app" / "ui" / "texts.js").read_text(encoding="utf-8")
        weight = str(sessionlogs.CACHE_READ_WEIGHT)
        notes = re.findall(r'"app\.cd\.note\.weighted": "([^"]*)"', source)
        self.assertEqual(len(notes), 2)
        self.assertIn(weight.replace(".", ","), notes[0])  # German
        self.assertIn(weight, notes[1])  # English


class ExportPeriodTests(TempHomeTestCase):
    """`costs` and `guard_stats` of `json` count from the start of the week, without a week the last 7 days."""

    def setUp(self) -> None:
        super().setUp()
        self.now = float(int(time.time()))
        self.reset = int(self.now + 3 * DAY)
        self.starts = self.reset - 7 * DAY
        self.root = Path(self._tmp.name) / "logs"
        write_lines(self.root / "proj" / "s1.jsonl", [
            response(self.starts - 1, "b0", "claude-opus-5-5", branch="before"),
            response(self.starts, "b1", "claude-opus-5-5", branch="onstart"),
            response(self.now - DAY, "b2", "claude-opus-5-5", branch="inside")])
        with paths.guard_log_file().open("w", encoding="utf-8") as handle:
            for ts in (self.starts - 1, self.starts, self.now - DAY):
                handle.write(json.dumps({"ts": ts, "decision": "none", "family": "sonnet", "level": "onpace"}) + "\n")
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root])
        patcher.start()
        self.addCleanup(patcher.stop)

    def measure(self, seven_day_reset: "int | None") -> None:
        windows = {"five_hour": Window("five_hour", 22, int(self.now + 7800))}
        if seven_day_reset is not None:
            windows["seven_day"] = Window("seven_day", 45, seven_day_reset)
        app.save_snapshot(Snapshot(int(self.now), "statusline", windows, plan="Max"), None)

    def export(self, **kw: object) -> dict:
        return json.loads(app.export_json(Config(), self.now, **kw))

    def features(self, data: dict) -> "set[str]":
        return {f["feature"] for f in data["costs"]["features"]}

    def test_with_a_week_both_sections_count_from_its_start(self) -> None:
        self.measure(self.reset)
        data = self.export()
        self.assertEqual(data["version"], 2)
        for name in ("costs", "guard_stats"):
            self.assertEqual((data[name]["since"], data[name]["until"], data[name]["basis"]),
                             (self.starts, int(self.now), "week"), name)
            self.assertEqual(data[name]["window_days"], 4)
        self.assertEqual(data["week"]["starts_at"], self.starts)

    def test_an_entry_on_the_start_counts_and_one_second_before_does_not(self) -> None:
        self.measure(self.reset)
        data = self.export()
        self.assertEqual(self.features(data), {"onstart", "inside"})
        self.assertEqual(data["guard_stats"]["starts"], 2)

    def test_the_sums_are_those_of_the_reports_for_the_same_period(self) -> None:
        self.measure(self.reset)
        data = self.export()
        period = (self.starts, int(self.now))
        self.assertEqual(data["costs"]["total_weighted"], costs.report(self.now, period=period)["total_weighted"])
        expected = guardstats.report(self.now, period=period)
        self.assertEqual({k: data["guard_stats"][k] for k in expected}, expected)

    def test_the_window_days_are_a_fraction_with_three_places(self) -> None:
        self.measure(self.reset)
        self.now += 0.3 * DAY + 7
        data = self.export()
        self.assertEqual(data["costs"]["window_days"], round((int(self.now) - self.starts) / DAY, 3))
        self.assertEqual(data["guard_stats"]["window_days"], data["costs"]["window_days"])

    def test_without_a_week_the_last_7_days_count(self) -> None:
        for reset in (None, int(self.now - 60)):  # no week window; the week is over and not measured again
            with self.subTest(seven_day_reset=reset):
                self.measure(reset)
                data = self.export()
                self.assertIsNone(data["week"])
                for name in ("costs", "guard_stats"):
                    self.assertEqual((data[name]["basis"], data[name]["window_days"]), ("last_7_days", 7), name)
                    self.assertEqual(data[name]["until"], int(self.now))
                self.assertEqual(data["costs"]["since"], int(self.now - 7 * DAY))
                self.assertEqual(data["guard_stats"]["since"], int(self.now - 7 * DAY))

    def test_without_a_week_both_sections_count_the_same_half_open_period(self) -> None:
        write_lines(self.root / "proj" / "s2.jsonl", [
            response(self.now, "c1", "claude-opus-5-5", branch="atnow"),
            response(self.now - 7 * DAY, "c2", "claude-opus-5-5", branch="atedge"),
            response(self.now - 7 * DAY - 1, "c3", "claude-opus-5-5", branch="beyond")])
        with paths.guard_log_file().open("a", encoding="utf-8") as handle:
            for ts in (self.now, self.now - 7 * DAY, self.now - 7 * DAY - 1):
                handle.write(json.dumps({"ts": ts, "decision": "none", "family": "sonnet", "level": "onpace"}) + "\n")
        data = self.export()
        self.assertEqual({f["feature"] for f in data["costs"]["features"]}, {"onstart", "inside", "before", "atedge"})
        self.assertEqual(data["guard_stats"]["starts"], 4)  # the three of the setup plus the one on the edge
        self.assertEqual((data["costs"]["since"], data["costs"]["until"]),
                         (data["guard_stats"]["since"], data["guard_stats"]["until"]))

    def test_without_a_measurement_the_last_7_days_count(self) -> None:
        data = self.export()
        self.assertIsNone(data["snapshot"])
        self.assertEqual((data["costs"]["basis"], data["guard_stats"]["basis"]), ("last_7_days", "last_7_days"))

    def test_an_invalid_period_gives_null_sections_and_keeps_every_other_field(self) -> None:
        self.measure(self.reset)
        good = self.export()
        bad = self.export_with_start(int(self.now))
        self.assertIsNone(bad["costs"])
        self.assertIsNone(bad["guard_stats"])
        sections = ("costs", "guard_stats", "costs_previous", "guard_stats_previous", "week", "five")
        self.assertEqual({k: v for k, v in bad.items() if k not in sections},
                         {k: v for k, v in good.items() if k not in sections})
        self.assertIsNotNone(bad["week"])
        self.assertIsNotNone(bad["costs_previous"])  # the week before the start is a valid period on its own
        self.assertIsNotNone(bad["guard_stats_previous"])

    def test_with_a_week_the_previous_week_counts_the_seven_days_before_its_start(self) -> None:
        self.measure(self.reset)
        data = self.export()
        for name in ("costs_previous", "guard_stats_previous"):
            self.assertEqual((data[name]["since"], data[name]["until"], data[name]["basis"], data[name]["window_days"]),
                             (self.starts - 7 * DAY, self.starts, "week", 7), name)
        self.assertEqual(self.features_of(data["costs_previous"]), {"before"})
        self.assertEqual(data["guard_stats_previous"]["starts"], 1)

    def features_of(self, report: dict) -> "set[str]":
        return {f["feature"] for f in report["features"]}

    def test_the_previous_sections_have_the_fields_of_the_current_ones(self) -> None:
        self.measure(self.reset)
        data = self.export()
        for name in ("costs", "guard_stats"):
            self.assertEqual(list(data[name + "_previous"]), list(data[name]), name)

    def test_the_previous_sums_are_those_of_the_reports_for_the_same_period(self) -> None:
        self.measure(self.reset)
        data = self.export()
        period = (self.starts - 7 * DAY, self.starts)
        self.assertEqual(data["costs_previous"]["total_weighted"], costs.report(self.now, period=period)["total_weighted"])
        expected = guardstats.report(self.now, period=period)
        self.assertEqual({k: data["guard_stats_previous"][k] for k in expected}, expected)

    def test_both_weeks_carry_the_same_files_and_generated_at(self) -> None:
        self.measure(self.reset)
        data = self.export()
        self.assertEqual((data["costs"]["files"], data["costs"]["generated_at"]),
                         (data["costs_previous"]["files"], data["costs_previous"]["generated_at"]))

    def test_without_a_week_there_is_no_previous_week(self) -> None:
        for reset in (None, int(self.now - 60)):
            with self.subTest(seven_day_reset=reset):
                self.measure(reset)
                data = self.export()
                self.assertIsNone(data["costs_previous"])
                self.assertIsNone(data["guard_stats_previous"])
        self.assertIsNone(self.export()["costs_previous"])

    def test_no_costs_makes_both_cost_fields_null_and_keeps_both_guard_sections(self) -> None:
        self.measure(self.reset)
        data = self.export(costs=False)
        self.assertIsNone(data["costs"])
        self.assertIsNone(data["costs_previous"])
        self.assertEqual((data["guard_stats"]["basis"], data["guard_stats_previous"]["basis"]), ("week", "week"))

    def test_an_invalid_period_keeps_the_previous_guard_complete(self) -> None:
        self.measure(self.reset)
        bad = self.export_with_start(int(self.now))
        self.assertIsNone(bad["guard_stats"])
        self.assertEqual(bad["guard_stats_previous"]["basis"], "week")

    def test_a_failing_guard_report_gives_null_in_both_weeks(self) -> None:
        self.measure(self.reset)
        with mock.patch("tokentempo.guardstats.report", side_effect=OSError("unreadable")):
            data = self.export()
        self.assertIsNone(data["guard_stats_previous"])

    def export_with_start(self, starts_at: int) -> dict:
        """An export whose week starts at `starts_at` (a period from there to now is empty or reversed)."""
        original = app._forecast_dict

        def moved(fc: object, resets_at: int, _starts: int) -> dict:
            return original(fc, resets_at, starts_at)  # type: ignore[arg-type]
        with mock.patch.object(app, "_forecast_dict", moved):
            return self.export()

    def test_a_failing_guard_report_gives_null_and_keeps_the_costs(self) -> None:
        self.measure(self.reset)
        with mock.patch("tokentempo.guardstats.report", side_effect=OSError("unreadable")):
            data = self.export()
        self.assertIsNone(data["guard_stats"])
        self.assertIsNotNone(data["costs"])

    def test_no_costs_keeps_the_guard_section_and_skips_the_report(self) -> None:
        self.measure(self.reset)
        data = self.export(costs=False)
        self.assertIsNone(data["costs"])
        self.assertEqual(data["guard_stats"]["basis"], "week")


class MeteringFieldTests(TempHomeTestCase):
    """`metering`: the tariff now, the periods of the running week and how many past weeks were converted."""

    RESET = 1_796_000_400 // 3600 * 3600 + WEEK
    START = RESET - WEEK

    def setUp(self) -> None:
        super().setUp()
        store = Store(paths.database_file())
        for n in (2, 1):
            for ts, used, reset in synthetic_week(self.RESET - n * WEEK, 60):
                store.record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, reset)}))

    def read(self, hour: int, periods: tuple) -> "list[object]":
        """`metering` of the week in `json`, `budget --json` and `budget_status`, `hour` hours into the week."""
        now = self.START + hour * 3600
        app.save_snapshot(Snapshot(now, "statusline", {
            "seven_day": Window("seven_day", 30, self.RESET),
            "five_hour": Window("five_hour", 22, now + 7800)}), None)
        if paths.budget_file().exists():
            paths.budget_file().unlink()
        with mock.patch.object(metering, "ANNOUNCED", periods), mock.patch("time.time", return_value=now):
            data = json.loads(app.export_json(Config(), now, costs=False))
            command = json.loads(app.budget_json(Config(), now))
            tool = json.loads(mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "budget_status"}})["result"]["content"][0]["text"])
        self.assertIsNone(data["five"]["metering"])
        for budget_data in (command, tool):
            self.assertIsNone(budget_data["windows"]["five"]["metering"])
        return [data["week"]["metering"], command["windows"]["week"]["metering"], tool["windows"]["week"]["metering"]]

    def assert_metering(self, hour: int, periods: tuple, expected: "dict | None") -> None:
        expected = None if expected is None else {**expected, "changes": []}    # no own entry here
        for found in self.read(hour, periods):
            self.assertEqual(found, expected)

    def test_it_follows_the_period_through_the_week_and_beyond(self) -> None:
        start, end = self.START + 40 * 3600, self.START + 100 * 3600
        promo = (metering.Period(start, end, 0.5),)

        def entry(phase: str, factor: float) -> dict:
            return {"factor": factor, "repriced_weeks": 2,
                    "periods": [{"start": start, "end": end, "factor": 0.5, "source": "announced",
                                 "phase": phase}]}

        for name, hour, expected in (("before", 39, entry("upcoming", 1.0)), ("in it", 40, entry("running", 0.5)),
                                     ("after", 100, entry("ended", 1.0))):
            with self.subTest(name):
                self.assert_metering(hour, promo, expected)

    def test_a_later_week_names_only_the_converted_history(self) -> None:
        past = (metering.Period(self.START - WEEK + 3600, self.START - 3600, 0.5),)
        self.assert_metering(30, past, {"factor": 1.0, "repriced_weeks": 1, "periods": []})

    def test_it_is_null_when_no_period_touches_the_week_or_its_history(self) -> None:
        later = (metering.Period(self.RESET + WEEK, self.RESET + 2 * WEEK, 0.5),)
        for name, periods in (("empty list", ()), ("elsewhere", later)):
            with self.subTest(name):
                self.assert_metering(30, periods, None)


class DetectedCase(TempHomeTestCase):
    """Three measured weeks, a running one and a series file for the detected periods."""

    RESET = MeteringFieldTests.RESET
    START = RESET - WEEK
    NOW = START + 60 * 3600
    FOUND = (START - 2 * WEEK + 30 * 3600, START - WEEK + 30 * 3600)

    def setUp(self) -> None:
        super().setUp()
        store = Store(paths.database_file())
        for n in (3, 2, 1):
            for ts, used, reset in synthetic_week(self.RESET - n * WEEK, 60):
                store.record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, reset)}))
        app.save_snapshot(Snapshot(self.NOW, "statusline",
                                   {"seven_day": Window("seven_day", 30, self.RESET)}), None)
        clock = mock.patch("time.time", return_value=self.NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.detect()

    def entry(self, start: int = FOUND[0], end: int = FOUND[1], factor: float = 0.5, running: bool = False) -> dict:
        return {"start": start, "end": end, "factor": factor, "running": running}

    def detect(self, *entries: dict) -> None:
        """The series file with these detected periods, as `refresh_changes` writes it."""
        first = (self.NOW - 4 * WEEK) // 3600
        write_json_atomic(paths.session_history_file(), {
            "generated_at": self.NOW, "start_hour": first,
            "values": [1000.0] * (self.NOW // 3600 - first + 1), "detected": list(entries)})

    def listed(self, *periods: tuple):
        return mock.patch.object(metering, "ANNOUNCED", tuple(metering.Period(*p) for p in periods))


class DetectedInForecastTests(DetectedCase):
    """A finished period in which a percent brought more counts like an entry of the announced list."""

    def outputs(self, config: "Config | None" = None) -> tuple:
        """The whole forecasts with their rhythm, the whole bench result and the converting periods."""
        forecast = forecasts.build_forecasts(app.load_snapshot(), self.NOW, config)
        return (forecast, app.benchmark_data(self.NOW, config),
                forecasts.effective_periods(config, self.NOW).converting)

    def shown(self) -> list:
        week = forecasts.build_forecasts(app.load_snapshot(), self.NOW)[0]
        return week.metering_state["periods"] if week.metering_state else []

    def test_a_running_or_a_dearer_period_changes_nothing(self) -> None:
        off = self.outputs(Config(detected_periods=False))
        for entry in (self.entry(running=True), self.entry(end=self.NOW, running=True), self.entry(factor=2.0),
                      self.entry(factor=0.996)):
            with self.subTest(entry=entry):
                self.detect(entry)
                self.assertEqual(self.outputs(), off)

    def test_a_finished_cheaper_period_counts_like_the_same_entry_of_the_list(self) -> None:
        nothing = self.outputs()
        with self.listed((*self.FOUND, 0.5)):
            announced, bench, converting = self.outputs()
        self.detect(self.entry(factor=0.5004))  # two places
        (week, five, rhythm_data), detected_bench, detected_converting = self.outputs()
        self.assertEqual((detected_bench, detected_converting), (bench, converting))
        self.assertNotEqual(detected_bench, nothing[1])
        self.assertNotEqual(week, nothing[0][0])
        self.assertEqual([p["source"] for p in week.metering_state["periods"]], [])  # it ended before this week
        self.assertEqual((week, five, rhythm_data), announced)

    def test_periods_names_each_source_with_its_own_factor(self) -> None:
        hour = 3600
        self.detect(self.entry(self.START + 10 * hour, self.START + 40 * hour, 0.6))
        with self.listed((self.START + 40 * hour, self.START + 90 * hour, 0.5)):
            self.assertEqual([(p["source"], p["factor"], p["start"], p["end"], p["phase"]) for p in self.shown()], [
                ("detected", 0.6, self.START + 10 * hour, self.START + 40 * hour, "ended"),
                ("announced", 0.5, self.START + 40 * hour, self.START + 90 * hour, "running")])

    def test_up_to_23_hours_beyond_the_list_change_nothing(self) -> None:
        start, end = self.FOUND
        with self.listed((start, end, 0.5)):
            alone = self.outputs()
            self.detect(self.entry(start - 23 * 3600, end + 23 * 3600, 0.6))
            self.assertEqual(self.outputs(), alone)

    def test_a_week_beyond_the_end_of_the_list_is_converted(self) -> None:
        start, end = self.FOUND
        with self.listed((start, end, 0.5)):
            alone = self.outputs()
            self.detect(self.entry(start, end + WEEK, 0.6))
            self.assertNotEqual(self.outputs()[1], alone[1])
            self.assertEqual(self.outputs()[2], (metering.Period(start, end, 0.5),
                                                 metering.Period(end, end + WEEK, 0.6)))

    def test_without_a_find_the_list_comes_out_as_it_is(self) -> None:
        with self.listed((*self.FOUND, 0.5)):
            self.assertIs(forecasts.effective_periods(None, self.NOW).converting, metering.ANNOUNCED)
            self.detect(self.entry(factor=0.6))     # all of it lies in the list
            self.assertIs(forecasts.effective_periods(None, self.NOW).converting, metering.ANNOUNCED)

    def test_entries_that_are_no_period_are_left_out(self) -> None:
        for bad in ({"start": "a"}, {"factor": 0.001}, {"end": self.FOUND[0]}, {"running": None}):
            with self.subTest(bad=bad):
                self.detect({**self.entry(), **bad})
                self.assertEqual(forecasts.effective_periods(None, self.NOW).converting, ())
        for text in ("[]", "{", '{"detected": 3}'):
            paths.session_history_file().write_text(text)
            self.assertEqual(forecasts.effective_periods(None, self.NOW).converting, ())

    def test_switching_off_takes_a_converted_period_back_at_once(self) -> None:
        self.detect(self.entry())
        app._run_bench({}, self.NOW, clock=BenchRunTests.Clock(0, 1))
        stored = json.loads(paths.benchmark_file().read_text())
        stored["by_distance"] = {str(d): {"e": 40.0, "n": 700} for d in range(1, 8)}   # a band nobody misses
        write_json_atomic(paths.benchmark_file(), stored)
        converted = forecasts.build_forecasts(app.load_snapshot(), self.NOW)
        converting = forecasts.effective_periods(None, self.NOW).converting
        self.assertIsNotNone(forecasts.read_bench(self.NOW, converting))    # kept at every later read
        self.assertIsNotNone(forecasts.read_bench(self.NOW + 3600, converting))
        app._update_budget(app.load_snapshot(), self.NOW, Config())
        budget_on = json.loads(paths.budget_file().read_text())["windows"]["week"]

        app.set_config("detected_periods", "off")
        self.detect(self.entry())   # an older file still names the period
        off = forecasts.build_forecasts(app.load_snapshot(), self.NOW)
        self.assertNotEqual(off[0], converted[0])
        budget_off = json.loads(paths.budget_file().read_text())["windows"]["week"]
        self.assertNotEqual(budget_off["forecast_pct"], budget_on["forecast_pct"])
        self.assertIsNone(budget_off["metering"])
        self.assertIsNone(forecasts.read_bench(self.NOW, forecasts.effective_periods(None, self.NOW).converting))
        paths.benchmark_file().unlink()
        self.detect()
        self.assertEqual(forecasts.build_forecasts(app.load_snapshot(), self.NOW), off)

    def collect(self, now: int, *entries: dict, error: "str | None" = None) -> int:
        """One collector run whose gathering leaves these periods; returns how often the bench ran."""
        def harvest(*_args: object, **_kw: object) -> str:
            self.detect(*entries)
            state = json.loads(paths.collector_state_file().read_text())
            state.pop("bootstrap_error", None)
            if error:
                state["bootstrap_error"] = error
            write_json_atomic(paths.collector_state_file(), state)
            return "ok"

        with mock.patch.object(usagehours, "harvest", side_effect=harvest), \
                mock.patch("tokentempo.installer.sync_fallback_copy"), \
                mock.patch.object(app.benchmark, "run", wraps=app.benchmark.run) as bench:
            app.collect(config=Config(), now=now)
        return bench.call_count

    def test_the_bench_runs_after_collecting_when_the_periods_have_changed_and_not_otherwise(self) -> None:
        found = [{"start": self.FOUND[0], "end": self.FOUND[1], "factor": 0.5}]
        self.assertEqual(self.collect(self.NOW), 1)                              # the run of the day
        # the next run does not poll yet; only what gathering derived gives a reason
        self.assertEqual(self.collect(self.NOW + 60), 0)
        self.assertEqual(self.collect(self.NOW + 120, self.entry(), error="x"), 1)
        self.assertEqual(json.loads(paths.benchmark_file().read_text())["periods"], found)
        state = json.loads(paths.collector_state_file().read_text())
        self.assertEqual((state["bench_periods"], state["bootstrap_error"]), (found, "x"))
        self.assertEqual(self.collect(self.NOW + 180, self.entry()), 0)
        state = json.loads(paths.collector_state_file().read_text())
        write_json_atomic(paths.collector_state_file(), {**state, "next_poll_at": self.NOW + 2 * DAY})
        self.assertEqual(self.collect(self.NOW + DAY, self.entry()), 0)         # a waiting run, a new day


class AnnouncedPeriodsSwitchTests(TempHomeTestCase):
    """`config announced_periods off` gives everywhere what an empty list gives, at once."""

    RESET = MeteringFieldTests.RESET
    START = RESET - WEEK
    NOW = START + 60 * 3600
    PERIODS = (metering.Period(START - WEEK + 30 * 3600, START - WEEK + 70 * 3600, 0.5),
               metering.Period(START + 40 * 3600, START + 100 * 3600, 0.5))

    def setUp(self) -> None:
        super().setUp()
        store = Store(paths.database_file())
        for n in (3, 2, 1):
            for ts, used, reset in synthetic_week(self.RESET - n * WEEK, 60):
                store.record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, reset)}))
        app.save_snapshot(Snapshot(self.NOW, "statusline",
                                   {"seven_day": Window("seven_day", 30, self.RESET)}), None)
        clock = mock.patch("time.time", return_value=self.NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def listed(self, periods: tuple):
        return mock.patch.object(metering, "ANNOUNCED", periods)

    def outputs(self) -> dict:
        """What `json`, the statusline, budget.json, `benchmark` and the rhythm show, without hysteresis."""
        if paths.budget_file().exists():
            paths.budget_file().unlink()
        data = json.loads(app.export_json(now=self.NOW, costs=False))
        return {"json": data, "statusline": app.handle_statusline("", now=self.NOW),
                "budget": json.loads(paths.budget_file().read_text()),
                "benchmark": app.benchmark_data(self.NOW), "rhythm": app.rhythm_json(self.NOW)}

    def test_off_is_an_empty_list_and_on_restores_the_old_state(self) -> None:
        with self.listed(()):
            empty = self.outputs()
        with self.listed(self.PERIODS):
            announced = self.outputs()
            for name in announced:
                self.assertNotEqual(announced[name], empty[name], name)
            app._run_bench({}, self.NOW, clock=BenchRunTests.Clock(0, 1))
            stored = json.loads(paths.benchmark_file().read_text())
            stored["by_distance"] = {str(d): {"e": 40.0, "n": 700} for d in range(1, 8)}   # a band nobody misses
            write_json_atomic(paths.benchmark_file(), stored)
            with_bench = self.outputs()["json"]["week"]
            self.assertNotEqual(with_bench["high"], announced["json"]["week"]["high"])

            app.set_config("announced_periods", "off")
            off = self.outputs()
            for name in off:
                self.assertEqual(off[name], empty[name], name)

            state = json.loads(paths.collector_state_file().read_text())
            app._run_bench(state, self.NOW + 60, clock=BenchRunTests.Clock(0, 1))
            recomputed = json.loads(paths.benchmark_file().read_text())
            self.assertEqual(recomputed["periods"], [])
            self.assertEqual(recomputed["generated_at"], self.NOW + 60)
            paths.benchmark_file().unlink()

            app.set_config("announced_periods", "on")
            self.assertEqual(self.outputs(), announced)

    def test_a_config_handed_in_decides_like_the_file(self) -> None:
        off = Config(announced_periods=False)

        def outputs(config: Config) -> list:
            if paths.budget_file().exists():
                paths.budget_file().unlink()
            week = json.loads(app.export_json(config, self.NOW, costs=False))["week"]
            line = app.handle_statusline("", config, self.NOW)
            budget_week = json.loads(paths.budget_file().read_text())["windows"]["week"]
            paths.budget_file().unlink()
            computed = json.loads(app.budget_json(config, self.NOW))     # without a file: budget.py computes
            return [week, line, budget_week, computed, app.benchmark_data(self.NOW, config)]

        with self.listed(()):
            empty = outputs(Config())
        with self.listed(self.PERIODS):
            self.assertEqual(outputs(off), empty)
            app.collect(config=off, now=self.NOW)
            self.assertEqual(json.loads(paths.benchmark_file().read_text())["periods"], [])

    def test_budget_json_is_new_right_after_the_switch(self) -> None:
        # one hour without usage, a week back: the history counts as converted, no figure moves
        sunday = self.START - WEEK + 6 * DAY
        with self.listed((metering.Period(sunday, sunday + 3600, 0.5),)):
            app.export_json(now=self.NOW, costs=False)
            announced = json.loads(paths.budget_file().read_text())
            week = announced["windows"]["week"]
            self.assertEqual(week["metering"], {"factor": 1.0, "repriced_weeks": 1, "periods": [], "changes": []})
            for switch, expected in (("off", None), ("on", week["metering"])):
                with self.subTest(switch), mock.patch("time.time", return_value=self.NOW + 5):
                    app.set_config("announced_periods", switch)
                    written = json.loads(paths.budget_file().read_text())
                    entry = written["windows"]["week"]
                    self.assertEqual(entry["metering"], expected)
                    self.assertEqual(written["written_at"], self.NOW + 5)
                    for key in ("level", "hint", "used_pct"):
                        self.assertEqual(entry[key], week[key])
                    self.assertEqual(round(entry["forecast_pct"]), round(week["forecast_pct"]))


def percent_files(now: int, reset: int, start_days: float = 2, running: bool = True) -> None:
    """A detected period in the series file and the values beside it, as `refresh_changes` writes them."""
    write_json_atomic(paths.session_history_file(), {
        "generated_at": now, "start_hour": now // 3600 - 48, "values": [1.0] * 48,
        "detected": [{"start": now - int(start_days * DAY), "end": now, "factor": .5, "running": running}]})
    write_json_atomic(paths.percent_value_file(), {
        "generated_at": now, "reset": reset, "now": 12.0, "usual": 6.0,
        "weeks": [{"reset": reset, "value": 12.0, "points": 15.0, "tokens": 180.0, "opus_share": 1.0,
                   "changed": "more", "running": True}],
        "course": [[now - 10800, None], [now, 12.0]], "usual_range": [5.0, 7.0]})


def strict_json(text: str) -> dict:
    def refuse(name: str) -> None:
        raise AssertionError(f"{name} in the output")

    return json.loads(text, parse_constant=refuse)


class PercentFieldTests(TempHomeTestCase):
    """What `json`, `budget --json` and `budget_status` say about the tokens a percent brings."""

    NOW = 1_796_071_626
    RESET = NOW + 3 * DAY
    CHANGE = {"from": NOW - 2 * DAY, "until": None, "ratio": 2.0, "phase": "running"}

    def setUp(self) -> None:
        super().setUp()
        app.save_snapshot(Snapshot(self.NOW, "statusline", {
            "seven_day": Window("seven_day", 30, self.RESET),
            "five_hour": Window("five_hour", 22, self.NOW + 7800)}), None)
        percent_files(self.NOW, self.RESET)
        clock = mock.patch("time.time", return_value=self.NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def export(self) -> dict:
        return strict_json(app.export_json(Config(), self.NOW, costs=False))

    def budget(self) -> dict:
        return strict_json(app.budget_json(Config(), self.NOW))["windows"]

    def test_json_carries_the_values_and_the_change_for_the_week_only(self) -> None:
        data = self.export()
        self.assertEqual(data["week"]["percent_change"], self.CHANGE)
        values = data["week"]["tokens_per_point"]
        self.assertEqual((values["now"], values["usual"], values["usual_range"]), (12.0, 6.0, [5.0, 7.0]))
        self.assertEqual(len(values["weeks"]), 1)
        self.assertEqual((data["five"]["percent_change"], data["five"]["tokens_per_point"]), (None, None))

    def test_budget_and_the_mcp_tool_name_the_change(self) -> None:
        windows = self.budget()
        self.assertEqual(windows["week"]["percent_change"], self.CHANGE)
        self.assertIsNone(windows["five"]["percent_change"])
        self.assertNotIn("tokens_per_point", windows["week"])
        tool = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "budget_status"}})
        self.assertEqual(strict_json(tool["result"]["content"][0]["text"])["windows"]["week"]["percent_change"],
                         self.CHANGE)

    def test_after_a_reset_now_is_not_the_old_week(self) -> None:
        percent_files(self.NOW, self.RESET - WEEK, start_days=9, running=False)
        week = self.export()["week"]
        self.assertIsNone(week["tokens_per_point"]["now"])
        self.assertEqual(week["tokens_per_point"]["usual"], 6.0)
        self.assertEqual([r["running"] for r in week["tokens_per_point"]["weeks"]], [False])

    def test_missing_empty_or_edited_files_give_null_and_never_fail(self) -> None:
        for text in (None, "", "[]", "{", "[" * 100000,
                     '{"reset": NaN, "now": Infinity, "weeks": 3, "detected": [{"start": 0, "end": 1e400}]}'):
            with self.subTest(text=(text or "")[:20]):
                for path in (paths.percent_value_file(), paths.session_history_file()):
                    if text is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_text(text)
                paths.budget_file().unlink(missing_ok=True)
                if text == "[" * 100000:
                    paths.session_history_file().unlink()  # the forecast's own reading of it is another matter
                week = self.export()["week"]
                self.assertIsNone(week["percent_change"])
                values = week["tokens_per_point"]
                self.assertTrue(values is None or (values["now"] is None and values["weeks"] == []), values)
                self.assertIsNone(self.budget()["week"]["percent_change"])

    def test_switched_off_the_change_goes_at_once_also_when_nothing_could_be_derived(self) -> None:
        self.budget()
        usagehours._open().close()
        with mock.patch.object(usagehours, "refresh_changes", return_value="busy"):
            app.set_config("detected_periods", "off")
        week = strict_json(app.export_json(None, self.NOW, costs=False))["week"]
        self.assertIsNone(week["percent_change"])
        self.assertEqual([r["changed"] for r in week["tokens_per_point"]["weeks"]], [None])
        self.assertEqual(week["tokens_per_point"]["usual"], 6.0)
        self.assertIsNone(json.loads(paths.budget_file().read_text())["windows"]["week"]["percent_change"])
        app.set_config("detected_periods", "on")
        self.assertEqual(json.loads(paths.budget_file().read_text())["windows"]["week"]["percent_change"],
                         self.CHANGE)

    def test_a_new_change_is_written_to_budget_json_within_the_interval(self) -> None:
        percent_files(self.NOW, self.RESET, start_days=40)  # too long to be a change
        app._update_budget(app.load_snapshot(), self.NOW, Config())
        percent_files(self.NOW, self.RESET)
        app._update_budget(app.load_snapshot(), self.NOW + 60, Config())
        self.assertEqual(json.loads(paths.budget_file().read_text())["windows"]["week"]["percent_change"],
                         self.CHANGE)

    def test_collect_writes_budget_json_again_after_it_has_derived_anew(self) -> None:
        for outcome, expected in (("ok", self.CHANGE), ("fresh", None)):
            with self.subTest(outcome=outcome):
                percent_files(self.NOW, self.RESET, start_days=40)
                paths.budget_file().unlink(missing_ok=True)

                def harvest(*_args: object, **_kw: object) -> str:
                    percent_files(self.NOW, self.RESET)
                    return outcome

                with mock.patch.object(usagehours, "harvest", side_effect=harvest), \
                        mock.patch("tokentempo.installer.sync_fallback_copy"):
                    app.collect(force=True, config=Config(), now=self.NOW)
                written = json.loads(paths.budget_file().read_text())["windows"]["week"]["percent_change"]
                self.assertEqual(written, expected)


class OwnEntriesInForecastTests(DetectedCase):
    """`metering.json` in the forecast and in what `json` says about it."""

    def own(self, start: int, end: "int | None", factor: "float | None" = None, ignore: bool = False) -> None:
        ownentries.add(ownentries.Entry(start, end, factor, ignore))

    def numbers(self) -> tuple:
        """Everything the forecast computes, without what it says about the periods."""
        week, five, rhythm_data = forecasts.build_forecasts(app.load_snapshot(), self.NOW)
        week.metering_state = None
        return week, five, rhythm_data, app.benchmark_data(self.NOW)

    def state(self) -> "dict | None":
        return forecasts.build_forecasts(app.load_snapshot(), self.NOW)[0].metering_state

    def week(self) -> dict:
        return strict_json(app.export_json(Config(), self.NOW, costs=False))["week"]

    def test_an_entry_with_the_data_of_the_list_gives_the_same_forecast(self) -> None:
        nothing = self.numbers()
        with self.listed((*self.FOUND, 0.5)):
            announced = self.numbers()
        self.own(*self.FOUND, 0.5)
        self.assertEqual(self.numbers(), announced)
        self.assertNotEqual(announced, nothing)

    def test_over_an_announced_period_only_the_entry_counts(self) -> None:
        start, end = self.START + 3600, self.START + 100 * 3600
        with self.listed((start, end, 0.5)):
            self.own(start, end, 2.0)
            state = self.state()
        self.assertEqual(state["factor"], 2.0)
        self.assertEqual([(p["source"], p["factor"], p["phase"]) for p in state["periods"]], [("own", 2.0, "running")])

    def test_a_lasting_entry_counts_on_top_and_is_named_without_an_end(self) -> None:
        start, end = self.START + 3600, self.START + 100 * 3600
        with self.listed((start, end, 0.5)):
            self.own(start, None, 4.0)
            week = self.week()
        self.assertEqual(week["metering"]["factor"], 2.0)
        self.assertEqual([(p["source"], p["factor"]) for p in week["metering"]["periods"]], [("announced", 0.5)])
        self.assertEqual(week["metering"]["changes"], [{"start": start, "factor": 4.0}])
        self.assertEqual(strict_json(app.budget_json(Config(), self.NOW))["windows"]["week"]["metering"],
                         week["metering"])

    def test_it_is_said_without_a_period_in_this_week_as_long_as_it_converts(self) -> None:
        self.assertIsNone(self.state())
        past = self.START - 2 * WEEK
        self.own(past, past + 48 * 3600, 4.0)
        state = self.state()
        self.assertEqual(state["periods"], [{"start": past, "end": past + 48 * 3600, "factor": 4.0,
                                             "source": "own", "phase": "ended"}])
        self.assertEqual(state["changes"], [])
        ownentries.remove(past)
        self.own(past, None, 4.0)
        state = self.state()
        self.assertEqual((state["periods"], state["changes"]), ([], [{"start": past, "factor": 4.0}]))

    def test_nothing_is_said_about_what_converts_nothing(self) -> None:
        long_ago = self.START - 20 * WEEK
        self.own(long_ago, long_ago + 3600, 4.0)                                  # beyond the history looked at
        self.own(self.START + 2 * WEEK, self.START + 2 * WEEK + 3600, 4.0)        # later than this week
        self.own(self.START + 3 * WEEK, None, 4.0)
        self.assertIsNone(self.state())

    def test_a_factor_of_one_is_said_like_any_other_factor(self) -> None:
        start, end = self.FOUND
        entry = {"start": start, "end": end, "factor": 1.0, "source": "own", "phase": "ended"}
        self.detect(self.entry())
        self.own(start, end, 1.0)
        for name, found in (("over a find", [self.entry()]), ("after the search dropped the find", [])):
            with self.subTest(name):
                self.detect(*found)
                week = self.week()
                budget = strict_json(app.budget_json(Config(), self.NOW))["windows"]["week"]
                self.assertEqual(week["metering"]["periods"], [entry])
                self.assertEqual(budget["metering"], week["metering"])
        with self.subTest("over an announced period"), self.listed((start + 3600, end + 3600, 0.5)):
            self.assertEqual(self.state()["periods"], [entry])

    def test_a_find_next_to_an_own_entry_is_not_converted(self) -> None:
        start, end = self.FOUND
        self.own(end + 24 * 3600, end + 48 * 3600, 4.0)
        alone = self.numbers()
        self.detect(self.entry())
        self.assertEqual(self.numbers(), alone)

    def test_ignoring_a_running_find_takes_the_field_away_at_once_and_changes_no_number(self) -> None:
        with self.listed((self.START + 3600, self.START + 100 * 3600, 0.5)):
            self.detect(self.entry(self.START, self.NOW, 0.5, True))
            before = self.numbers()
            self.assertEqual(self.week()["percent_change"]["phase"], "running")
            self.own(self.START, self.NOW + 3600, ignore=True)
            self.assertIsNone(self.week()["percent_change"])
            self.assertEqual(self.numbers(), before)
        self.assertIsNone(strict_json(app.budget_json(Config(), self.NOW))["windows"]["week"]["percent_change"])

    def test_ignoring_a_converted_find_keeps_it_converted(self) -> None:
        self.detect(self.entry(end=self.START + 3600))
        before = self.numbers()
        self.assertIsNotNone(self.week()["percent_change"])
        self.own(self.START - 3600, self.START, ignore=True)
        self.assertIsNone(self.week()["percent_change"])
        self.assertEqual(self.numbers(), before)

    def test_a_damaged_file_counts_for_nothing_and_fails_nowhere(self) -> None:
        app.handle_statusline(statusline_payload(30, self.RESET), Config(), self.NOW)    # the sample it adds
        nothing = self.numbers()
        for content in (b"", b"{", b"[" * 100000, b'{"version": 1, "periods": [{"start": NaN}]}',
                        b'{"version": 1, "periods": [{"start": 1' + b"0" * 5000 + b"}]}"):
            with self.subTest(content=content[:40]):
                paths.metering_file().write_bytes(content)
                paths.benchmark_file().unlink(missing_ok=True)    # `collect` below writes one
                self.assertEqual(self.numbers(), nothing)
                self.assertIsNone(self.week()["metering"])
                self.assertIn("%", app.handle_statusline(statusline_payload(30, self.RESET), Config(), self.NOW))
                strict_json(app.budget_json(Config(), self.NOW))
                with mock.patch.object(usagehours, "harvest", return_value="fresh"), \
                        mock.patch("tokentempo.installer.sync_fallback_copy"):
                    app.collect(force=True, config=Config(), now=self.NOW)


class DetectedPeriodsSwitchTests(TempHomeTestCase):
    """`config detected_periods` acts at once."""

    NOW = 1_796_071_626

    def setUp(self) -> None:
        super().setUp()
        app.save_snapshot(Snapshot(self.NOW, "statusline",
                                   {"seven_day": Window("seven_day", 30, self.NOW + DAY)}), None)
        clock = mock.patch("time.time", return_value=self.NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def test_json_names_the_state(self) -> None:
        self.assertIs(json.loads(app.export_json(costs=False))["detected_periods"], True)
        app.set_config("detected_periods", "off")
        self.assertIs(json.loads(app.export_json(costs=False))["detected_periods"], False)

    def test_the_derived_files_and_budget_json_are_written_at_once(self) -> None:
        usagehours._open().close()  # without a history there is nothing to derive
        with mock.patch.object(usagehours, "refresh_changes", return_value="ok") as refresh:
            self.assertEqual(app.set_config("detected_periods", "off"), "detected_periods = False")
            refresh.assert_called_once_with(self.NOW)
            self.assertEqual(json.loads(paths.budget_file().read_text())["written_at"], self.NOW)
            app.set_config("detected_periods", "off")
            refresh.assert_called_once()

    def test_a_busy_lock_or_a_failure_says_when_it_takes_effect(self) -> None:
        usagehours._open().close()
        later = "detected_periods = {} (takes effect with the next collection)"
        with locking.exclusive(paths.changes_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            self.assertEqual(app.set_config("detected_periods", "off"), later.format(False))
        with mock.patch.object(usagehours, "refresh_changes", side_effect=sqlite3.OperationalError("locked")):
            self.assertEqual(app.set_config("detected_periods", "on"), later.format(True))
        self.assertIs(load_config().detected_periods, True)

    def test_without_a_history_no_database_appears(self) -> None:
        paths.database_file().unlink(missing_ok=True)
        with mock.patch.object(usagehours, "refresh_changes") as refresh:
            app.set_config("detected_periods", "off")
        refresh.assert_not_called()


class JsonContractTests(TempHomeTestCase):
    """`tokentempo json` and its description in docs/cli.md must not drift apart."""

    NOW = 1_796_071_626     # fixed, so that the period below always runs

    def setUp(self) -> None:
        super().setUp()
        self.now = float(self.NOW)
        hour = self.NOW // 3600 * 3600
        own = mock.patch.object(metering, "ANNOUNCED", (metering.Period(hour - 3600, hour + 3600, 0.5),))
        own.start()
        self.own_periods = own
        ownentries.add(ownentries.Entry(hour - 7200, None, 2.0))    # so that `metering.changes[]` has an entry
        reset = int(self.now + 3 * DAY)
        app.save_snapshot(Snapshot(int(self.now), "statusline", {
            "seven_day": Window("seven_day", 45, reset), "five_hour": Window("five_hour", 22, int(self.now + 7800))},
            plan="Max"), None)
        paths.collector_state_file().write_text(json.dumps(
            {"last_run": 1, "last_outcome": "ok", "next_poll_at": 2}))
        with paths.guard_log_file().open("w", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": self.now - DAY, "decision": "none", "family": "sonnet", "level": "onpace",
                                     "factor": 1.2, "toolUseId": "toolu_A", "subagent_type": "builder"}) + "\n")
        self.root = Path(self._tmp.name) / "logs"
        write_lines(self.root / "proj" / "s1.jsonl", [response(self.now - DAY, "m1", "claude-opus-5-5")])
        agents = self.root / "proj" / "s1" / "subagents"
        write_lines(agents / "agent-a1.jsonl", [response(self.now - DAY, "a1", "claude-sonnet-5-5", sidechain=True)])
        write_meta(agents / "agent-a1.meta.json", "builder", "sonnet", "toolu_A")
        patcher = mock.patch("tokentempo.sessionlogs.log_roots", return_value=[self.root])
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.own_periods.stop()     # before the base class restores the list it replaced itself
        super().tearDown()

    def export(self) -> dict:
        return json.loads(app.export_json(Config(), self.now))

    def exports(self) -> "list[dict]":
        """An export with own weekly history (rhythm without `source`) and one with logs only (with `source`)."""
        store = Store(paths.database_file())
        for k in range(1, 4):
            for ts, used, r in synthetic_week(int(self.now + 3 * DAY) - k * WEEK, 70 + k):
                store.record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, r)}))
        percent_files(self.NOW, int(self.now + 3 * DAY))
        with closing(usagehours._open()) as conn:  # without rows `costs.projects` would be null
            conn.execute("INSERT INTO names (text) VALUES ('/work/app')")
            conn.execute("INSERT INTO usage_hours (hour, project, input_tokens, output_tokens, cache_creation_tokens, "
                         "cache_read_tokens) VALUES (?, 1, 1, 1, 1, 1)", ((int(self.now - DAY) // 3600) * 3600,))
            conn.execute("INSERT INTO harvest VALUES (1, ?, ?)", (self.NOW, self.NOW - WEEK))
        with_history = self.export()
        self.assertNotIn("source", with_history["rhythm"])
        paths.database_file().unlink()
        percent_files(self.NOW, int(self.now + 3 * DAY))
        from_logs = self.export()
        self.assertEqual(from_logs["rhythm"]["source"], "logs")
        return [with_history, from_logs]

    def check(self, exported: "set[str]", documented: "set[str]", where: str) -> None:
        problems = [f"Feld `{name}` kommt aus export_json, steht aber nicht im Abschnitt {where} von docs/cli.md"
                    for name in sorted(exported - documented)]
        problems += [f"Feld `{name}` steht im Abschnitt {where} von docs/cli.md, kommt aber nicht aus export_json"
                     for name in sorted(documented - exported)]
        self.assertEqual(problems, [])

    def test_version_is_2(self) -> None:
        self.assertEqual(self.export()["version"], 2)

    def test_every_exported_field_is_documented_and_the_other_way_round(self) -> None:
        data = self.exports()
        exported = set().union(*(exported_fields(d, MAPS["json"]) for d in data))
        self.check(exported, documented_fields(doc_section("json", r"^## ")), "`json`")

    def test_the_percent_change_of_budget_json_matches_its_table(self) -> None:
        percent_files(self.NOW, int(self.now + 3 * DAY))
        week = json.loads(app.budget_json(Config(), self.now))["windows"]["week"]

        def change(names: "set[str]") -> "set[str]":
            return {name for name in names if "percent_change" in name}

        self.check(change(exported_fields(week, ())),
                   change(documented_fields(doc_section("budget --json", r"^## "))), "`budget --json`")

    def test_metering_and_the_pace_ratio_match_their_tables(self) -> None:
        def metering_fields(names: "set[str]") -> "set[str]":
            return {name for name in names if "metering" in name or name.endswith("pace_ratio")}

        data = self.export()
        week = data["week"]
        self.assertGreater(week["pace_ratio"], 0)
        self.assertIsNone(data["five"]["pace_ratio"])
        self.assertEqual(week["metering"]["periods"][0]["phase"], "running")
        budget_week = json.loads(app.budget_json(Config(), self.now))["windows"]["week"]
        documented = documented_fields(doc_section("json", r"^## "))
        self.assertIn("week.pace_ratio", documented)
        self.check(metering_fields(exported_fields({"week": week}, MAPS["json"])),
                   {n for n in metering_fields(documented) if not n.startswith("five.")}, "`json`")
        section = doc_section("budget --json", r"^## ")
        self.check(metering_fields(exported_fields(budget_week, ())),
                   metering_fields(documented_fields(section)), "`budget --json`")

    def test_guard_stats_fields_match_their_section(self) -> None:
        data = self.exports()[0]["guard_stats"]
        self.check(exported_fields(data, MAPS["guard_stats"]),
                   documented_fields(doc_section("guard-stats", r"^## ")), "`guard-stats`")

    def test_costs_fields_match_their_section(self) -> None:
        data = self.exports()[0]["costs"]
        self.assertTrue(data["features"] and data["roles"], "test data must fill both lists")
        self.check(exported_fields(data, MAPS["costs"]),
                   documented_fields(doc_section("costs", r"^#{2,3} ")), "`costs`")


class CollectFallbackCopyTests(TempHomeTestCase):
    """collect run from a Homebrew origin brings the copy in the data folder level (and never fails because of it)."""

    def prepare(self) -> Path:
        from tokentempo import installer
        prefix = Path(self._tmp.name).resolve() / "prefix"
        origin = prefix / "Cellar/tokentempo/0.2.0/libexec"
        (origin / "src/tokentempo").mkdir(parents=True)
        (origin / "src/cli.py").write_text("print(1)\n")
        (origin / "src/tokentempo/mod.py").write_text("X = 1\n")
        (prefix / "opt").mkdir()
        (prefix / "opt/tokentempo").symlink_to(origin.parent)
        lay = installer.layout()
        lay.data.mkdir(parents=True, exist_ok=True)
        lay.record.write_text(json.dumps({"version": 1, "origin": "homebrew",
                                          "origin_path": str(prefix / "opt/tokentempo/libexec")}))
        (lay.app / "src/tokentempo").mkdir(parents=True)
        (lay.app / "src/cli.py").write_text("print(1)\n")
        (lay.app / "src/tokentempo/mod.py").write_text("X = 1\n")
        return origin

    def run_collect(self, origin: Path, now: float, **kw) -> str:
        with mock.patch.object(app, "_core_root", return_value=origin):
            return app.collect(config=Config(), now=now, **kw)

    def test_a_changed_origin_file_reaches_the_copy_before_the_waiting_return(self) -> None:
        from tokentempo import installer
        origin = self.prepare()
        now = time.time()
        self.run_collect(origin, now)
        self.assertEqual(self.run_collect(origin, now + 60), "waiting")
        (origin / "src/tokentempo/mod.py").write_text("X = 2\n")
        self.assertEqual(self.run_collect(origin, now + 120), "waiting")
        self.assertEqual((installer.layout().app / "src/tokentempo/mod.py").read_text(), "X = 2\n")

    def test_an_equal_copy_is_not_rewritten(self) -> None:
        from tokentempo import installer
        origin = self.prepare()
        self.run_collect(origin, time.time())
        mtimes = {p: p.stat().st_mtime_ns for p in installer.layout().app.rglob("*")}
        self.run_collect(origin, time.time() + 1000)
        self.assertEqual({p: p.stat().st_mtime_ns for p in installer.layout().app.rglob("*")}, mtimes)

    def test_a_failure_does_not_change_the_result_and_is_logged(self) -> None:
        origin = self.prepare()
        now = time.time()
        expected = self.run_collect(origin, now)
        with mock.patch("tokentempo.installer.sync_fallback_copy", side_effect=OSError("disk full")), \
                mock.patch("sys.stderr") as err:
            self.assertEqual(self.run_collect(origin, now + 5000, force=True), self.run_collect(origin, now + 9000,
                                                                                                 force=True))
        self.assertEqual(expected, "stale-no-fallback")
        self.assertIn("disk full", "".join(str(c.args[0]) for c in err.write.call_args_list))

    def test_without_an_install_record_nothing_happens(self) -> None:
        from tokentempo import installer
        origin = self.prepare()
        installer.layout().record.unlink()
        (origin / "src/tokentempo/mod.py").write_text("X = 2\n")
        self.run_collect(origin, time.time())
        self.assertEqual((installer.layout().app / "src/tokentempo/mod.py").read_text(), "X = 1\n")


class ExportCoreVersionTests(TempHomeTestCase):
    def test_json_carries_the_version_of_the_running_core(self) -> None:
        from tokentempo import __version__
        self.assertEqual(json.loads(app.export_json(Config(), time.time(), costs=False))["core_version"], __version__)


class BootstrapUnreachableTests(TempHomeTestCase):
    def test_the_command_says_which_folder_in_both_languages(self) -> None:
        import contextlib
        import io

        import cli
        gone = Path(self._tmp.name) / "gone\u202e"
        (paths.data_dir() / "install.json").write_text(json.dumps({"claude_config_dir": str(gone)}))
        self.assertEqual(app.bootstrap(), "unreachable")
        for language, word in (("de", "nicht erreichbar"), ("en", "cannot be reached")):
            paths.config_file().write_text(json.dumps({"language": language}))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["bootstrap"]), 0)
            self.assertIn(word, out.getvalue())
            self.assertIn("gone?", out.getvalue())
            self.assertNotIn("\u202e", out.getvalue())


if __name__ == "__main__":
    unittest.main()