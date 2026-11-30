from __future__ import annotations

import json
import time
import unittest
from unittest import mock

from helpers import TempHomeTestCase, WEEK, synthetic_week
from tokentempo import app, paths
from tokentempo.config import Config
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
             mock.patch.object(app, "probe") as probe, \
             mock.patch.object(app, "fetch_usage", return_value=precise):
            self.assertEqual(app.collect(config=Config(api_fallback=True), now=now), "changed")
            probe.assert_not_called()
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
        with mock.patch.object(app, "fetch_usage") as fetch, mock.patch.object(app, "probe") as probe:
            self.assertEqual(app.collect(config=config, now=now), "fresh-shared-cache")
            fetch.assert_not_called()
            probe.assert_not_called()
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
        with mock.patch.object(app, "mac_idle_seconds", return_value=0), \
             mock.patch.object(app, "probe", side_effect=app.ProbeError("x")):
            self.assertNotIn("fresh", app.collect(config=Config(shared_caches=[old]), now=now + 1, force=True))
        self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 30)

    def test_fallback_disabled_by_default(self) -> None:
        now = time.time()
        self._state(7200, now)
        with mock.patch.object(app, "fetch_usage") as fetch:
            self.assertEqual(app.collect(config=Config(usage_probe=False), now=now), "stale-no-fallback")
            fetch.assert_not_called()

    def test_backoff_and_rate_limit(self) -> None:
        now = time.time()
        self._state(7200, now)
        config = Config(api_fallback=True, usage_probe=False)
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

    def test_usage_probe_is_rate_limited_and_monotonic(self) -> None:
        from tokentempo.usageprobe import ProbeCostError
        now = time.time()
        self._state(7200, now)
        fresh = Snapshot(int(now), "usage-probe", {"seven_day": Window("seven_day", 35, int(now + WEEK / 2))})
        with mock.patch.object(app, "mac_idle_seconds", return_value=0), \
             mock.patch.object(app, "probe", return_value=fresh) as probe:
            self.assertEqual(app.collect(config=Config(), now=now), "probe-changed")
            self.assertEqual(app.load_snapshot().windows["seven_day"].used_pct, 35)
            # Stale again soon after: no second probe within probe_min_minutes.
            self._state(7200, now + 1000)
            self.assertEqual(app.collect(config=Config(), now=now + 1000), "stale-probe-waiting")
            self.assertEqual(probe.call_count, 1)
        with mock.patch.object(app, "mac_idle_seconds", return_value=0), \
             mock.patch.object(app, "probe", side_effect=ProbeCostError("cost")):
            app.collect(config=Config(), now=now + 4000)
        state = json.loads(paths.collector_state_file().read_text())
        self.assertIn("probe_disabled", state)  # never again after a reported cost

    def test_idle_mac_is_not_polled(self) -> None:
        now = time.time()
        self._state(7200, now)
        with mock.patch.object(app, "mac_idle_seconds", return_value=3 * 3600), \
             mock.patch.object(app, "fetch_usage") as fetch:
            self.assertEqual(app.collect(config=Config(api_fallback=True), now=now), "idle")
            fetch.assert_not_called()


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
    def test_menu_and_detail(self) -> None:
        reset = int(time.time() + 3 * 86400)
        store = Store(paths.database_file())
        for k in range(1, 4):
            for ts, used, r in synthetic_week(reset - k * WEEK, 70 + k):
                store.record(Snapshot(ts, "statusline", {"seven_day": Window("seven_day", used, r)}))
        now = time.time()
        snap = Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 45, reset),
                                                  "five_hour": Window("five_hour", 22, int(now + 7800))})
        app.save_snapshot(snap, None)
        menu = app.menu(Config(language="en"), now)
        self.assertIn("Weekly limit", menu)
        self.assertIn("5-hour window", menu)
        html = paths.detail_file()
        app.detail(config=Config(language="de"), now=now)
        text = html.read_text()
        self.assertIn("Wochenlimit", text)
        self.assertIn("<svg", text)

    def test_json_export(self) -> None:
        now = time.time()
        app.save_snapshot(Snapshot(int(now), "statusline", {"seven_day": Window("seven_day", 40, int(now + WEEK / 2))}), None)
        data = json.loads(app.export_json(Config(), now))
        self.assertEqual(data["week"]["status"], "room")
        self.assertAlmostEqual(data["week"]["point"], 80, delta=0.5)
        self.assertIsNone(data["five"])
        self.assertEqual(json.loads(app.export_json(Config(), now))["snapshot"]["source"], "statusline")

    def test_json_without_data(self) -> None:
        self.assertIsNone(json.loads(app.export_json(Config()))["week"])

    def test_menu_without_data(self) -> None:
        self.assertIn("Claude ?", app.menu(Config(language="en")))


if __name__ == "__main__":
    unittest.main()
