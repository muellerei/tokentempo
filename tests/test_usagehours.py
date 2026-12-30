"""Usage per hour kept from the session logs: counting, retention, projects, what is never stored."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from helpers import DAY, SECRET, TempHomeTestCase, remember_claude_dir, response, save_config
from test_changes import SEEDS, SONNET, OPUS, T0, token_hours, trajectory, week_samples
from tokentempo import app, changes, forecasts, historycopy, locking, metering, ownentries, paths, sessionlogs, usagehours
from tokentempo.config import Config
from tokentempo.jsonio import read_json, write_json_atomic
from tokentempo.model import Snapshot, Window
from tokentempo.store import Store

# Taken at import, before any test replaces it.
LOG_ROOTS = sessionlogs.log_roots
NOW = 1795600000.0  # 2026-11-24
HOUR = 3600
H = (int(NOW) // HOUR - 10) * HOUR  # a full hour ten hours ago

TEXT_COLUMNS = ("cwd", "project", "branch", "model", "effort", "speed", "agent", "skill", "mcp", "entrypoint")
NUMBER_COLUMNS = ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens",
                  "thinking_tokens", "responses")


class HarvestTestCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self._work = tempfile.TemporaryDirectory()
        base = Path(self._work.name).resolve()
        self.root = base / "logs"
        self.home = base / "home"
        self.temp = base / "temp"
        for folder in (self.root, self.home, self.temp):
            folder.mkdir()
        self.places = usagehours.Places(str(self.home), (str(self.temp),))

    def tearDown(self) -> None:
        self._work.cleanup()
        super().tearDown()

    def log(self, name: str, *records: object, append: bool = False) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a" if append else "w", encoding="utf-8") as handle:
            handle.writelines(json.dumps(record) + "\n" for record in records)
        return path

    def harvest(self, now: float = NOW, backlog: bool = True, **kw: object) -> str:
        return usagehours.harvest(now, backlog=backlog, roots=[self.root], places=self.places, **kw)

    def query(self, sql: str) -> list:
        with closing(sqlite3.connect(str(paths.database_file()))) as conn:
            return conn.execute(sql).fetchall()

    def rows(self) -> list:
        texts = ", ".join(f"(SELECT text FROM names WHERE id = {c}) AS {c}" for c in TEXT_COLUMNS)
        with closing(sqlite3.connect(str(paths.database_file()))) as conn:
            conn.row_factory = sqlite3.Row
            found = conn.execute(f"SELECT hour, sidechain, {texts}, {', '.join(NUMBER_COLUMNS)} FROM usage_hours "
                                 "ORDER BY hour").fetchall()
        return [dict(row) for row in found]

    def per_hour(self) -> dict:
        sums: dict = {}
        for row in self.rows():
            total = sums.setdefault(row["hour"], [0] * len(NUMBER_COLUMNS))
            for i, column in enumerate(NUMBER_COLUMNS):
                total[i] += row[column]
        return sums


def one(count: int = 1) -> list:
    """The sums of `count` responses with the usage of the helpers."""
    return [10 * count, 5 * count, 20 * count, 100 * count, 0, count]


def rec(ts: float, msg_id: str, **kw: object) -> dict:
    return response(ts, msg_id, "claude-opus-5-5", **kw)


class CountingTests(HarvestTestCase):
    def test_sums_per_hour_and_kind_each_response_once(self) -> None:
        self.log("p/s.jsonl", rec(H + 10, "a"), rec(H + 11, "a"), rec(H + 20, "b"), rec(H + HOUR, "c"))
        self.assertEqual(self.harvest(), "ok")
        self.assertEqual(self.per_hour(), {H: one(2), H + HOUR: one()})
        before = self.rows()
        self.assertEqual(self.harvest(NOW + HOUR), "ok")
        self.assertEqual(self.rows(), before)

    def test_all_fields_of_a_response_are_kept(self) -> None:
        record = rec(H, "a", sidechain=True, cwd="/srv/x")
        record.update(effort="high", attributionAgent="bauer", attributionSkill="tdd",
                      attributionMcpServer="qmd", entrypoint="cli")
        record["message"]["usage"] = dict(record["message"]["usage"], speed="fast",
                                          output_tokens_details={"thinking_tokens": 3})
        self.log("p/s.jsonl", record)
        self.harvest()
        self.assertEqual(self.rows(), [dict(
            hour=H, sidechain=1, cwd="/srv/x", project="/srv/x", branch="feat-a", model="claude-opus-5-5",
            effort="high", speed="fast", agent="bauer", skill="tdd", mcp="qmd", entrypoint="cli",
            input_tokens=10, output_tokens=5, cache_creation_tokens=20, cache_read_tokens=100,
            thinking_tokens=3, responses=1)])

    def test_missing_or_non_text_fields_are_null(self) -> None:
        record = rec(H, "a", branch=None)
        record.update(effort=3, entrypoint=["x"])
        del record["cwd"]
        self.log("p/s.jsonl", record)
        self.harvest()
        row = self.rows()[0]
        self.assertEqual([row[c] for c in ("cwd", "project", "branch", "effort", "entrypoint")], [None] * 5)

    def test_one_response_in_two_logs_counts_once_in_either_read_order(self) -> None:
        for names in (("p/a.jsonl", "p/b.jsonl"), ("p/b.jsonl", "p/a.jsonl")):
            with self.subTest(first=names[0]):
                self.log(names[0], rec(H, "a", branch="one"))
                self.log(names[1], rec(H, "a", branch="two"))
                for step in range(3):
                    self.harvest(NOW + step * HOUR, full=True)
                    self.assertEqual(self.per_hour(), {H: one()})

    def test_response_across_two_hours_with_a_run_between(self) -> None:
        for second_run in (H + HOUR + 60, H + 2 * HOUR + 60):
            with self.subTest(second_run=second_run):
                if paths.database_file().exists():
                    paths.database_file().unlink()
                self.log("p/s.jsonl", rec(H + HOUR - 5, "a"))
                self.harvest(second_run - HOUR)
                self.log("p/s.jsonl", rec(H + HOUR + 5, "a"), append=True)
                self.harvest(second_run)
                self.assertEqual(self.per_hour(), {H: one()})

    def test_the_hour_of_the_last_success_is_replaced_and_completed(self) -> None:
        self.log("p/s.jsonl", rec(H + 1, "a"))
        self.harvest(H + 60)
        self.log("p/s.jsonl", rec(H + 120, "b"), append=True)
        self.harvest(H + HOUR + 60)
        self.assertEqual(self.per_hour(), {H: one(2)})


class NumberTests(HarvestTestCase):
    def test_bad_token_counts_leave_out_the_response_only(self) -> None:
        records = []
        for i, bad in enumerate((float("inf"), float("nan"), -1, 10 ** 9 + 1, 10 ** 400)):
            record = rec(H, f"bad{i}")
            record["message"]["usage"] = dict(record["message"]["usage"], input_tokens=bad)
            records.append(record)
        thinking = rec(H, "think")
        thinking["message"]["usage"] = dict(thinking["message"]["usage"],
                                            output_tokens_details={"thinking_tokens": float("inf")})
        late = rec(H, "time")
        late["timestamp"] = float("inf")
        self.log("p/s.jsonl", *records, thinking, late, ["usage"], rec(H, "good"), rec(NOW + HOUR, "future"))
        self.assertEqual(self.harvest(), "ok")
        self.assertEqual(self.per_hour(), {H: one()})


class KeepTests(HarvestTestCase):
    def test_deleted_logs_shrink_no_hour(self) -> None:
        log = self.log("p/s.jsonl", rec(H, "a"), rec(H + HOUR, "b"))
        other = self.log("p/t.jsonl", rec(H + HOUR, "c"))
        self.harvest(H + HOUR + 60)
        kept = self.per_hour()
        other.unlink()
        self.harvest(H + 2 * HOUR)
        self.assertEqual(self.per_hour(), kept)
        log.unlink()
        self.harvest(H + 3 * HOUR, full=True)
        self.assertEqual(self.per_hour(), kept)

    def test_rows_older_than_the_retention_are_dropped(self) -> None:
        self.log("p/s.jsonl", rec(NOW - 399 * DAY, "young"))
        self.harvest(NOW - 2 * DAY)
        self.log("p/t.jsonl", rec(NOW - 399 * DAY + 3 * DAY, "younger"))
        self.harvest(NOW - 2 * DAY + HOUR, full=True)
        self.assertEqual(sum(v[-1] for v in self.per_hour().values()), 2)
        self.harvest(NOW + 2 * DAY)  # the first response is now 401 days old
        self.assertEqual(sum(v[-1] for v in self.per_hour().values()), 1)
        self.assertEqual(self.query("SELECT COUNT(*) FROM names WHERE text = 'feat-a'"), [(1,)])

    def test_names_no_row_uses_are_dropped(self) -> None:
        self.log("p/s.jsonl", rec(NOW - 399 * DAY, "old", branch="gone-branch"))
        self.harvest(NOW - 2 * DAY)
        self.assertEqual(self.query("SELECT COUNT(*) FROM names"), [(3,)])
        self.harvest(NOW + 2 * DAY)
        self.assertEqual(self.query("SELECT COUNT(*) FROM names"), [(0,)])

    def test_the_first_run_reads_400_days_back(self) -> None:
        self.log("p/s.jsonl", rec(NOW - 401 * DAY, "old"), rec(NOW - 399 * DAY, "young"))
        self.harvest()
        self.assertEqual(sum(v[-1] for v in self.per_hour().values()), 1)


class RunTests(HarvestTestCase):
    def test_fresh_pending_and_busy(self) -> None:
        self.log("p/s.jsonl", rec(H, "a"))
        self.assertEqual(self.harvest(H + 60, backlog=False), "pending")  # nothing kept yet
        self.assertEqual(self.harvest(H + 60), "ok")
        self.assertEqual(self.harvest(H + 120), "fresh")
        self.assertEqual(self.harvest(H + 60 + DAY + 1, backlog=False), "pending")
        self.assertEqual(self.harvest(H + 60 + DAY, backlog=False), "ok")

    def test_a_held_lock_ends_the_run_at_once_and_writes_nothing(self) -> None:
        self.log("p/s.jsonl", rec(H, "a"))
        for lock in (paths.usage_lock_file(), paths.changes_lock_file()):
            with self.subTest(lock=lock.name), locking.exclusive(lock), \
                    mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
                self.assertEqual(self.harvest(), "busy")
                if paths.database_file().exists():
                    self.assertEqual(self.rows(), [])
                    self.assertEqual(self.query("SELECT * FROM harvest"), [])

    def test_a_failure_is_noted_and_removed_by_the_next_success(self) -> None:
        paths.collector_state_file().write_text(json.dumps({"interval": 900}))
        with mock.patch.object(usagehours, "unique_usage", side_effect=RuntimeError("broken")):
            self.assertEqual(self.harvest(), "failed")
        state = json.loads(paths.collector_state_file().read_text())
        self.assertEqual(state, {"interval": 900, "bootstrap_error": "broken"})
        self.assertEqual(self.harvest(), "ok")
        self.assertEqual(json.loads(paths.collector_state_file().read_text()), {"interval": 900})

    def test_complete_from(self) -> None:
        def complete_from() -> int:
            return self.query("SELECT complete_from FROM harvest")[0][0]

        def full_hour(ts: float) -> int:
            return -(int(-ts) // HOUR) * HOUR

        self.log("p/s.jsonl", rec(NOW - 100 * DAY, "old"))
        self.harvest()
        self.assertEqual(complete_from(), full_hour(NOW - 30 * DAY))
        self.harvest(NOW + 30 * DAY)  # as long as the logs are kept: nothing was lost
        self.assertEqual(complete_from(), full_hour(NOW - 30 * DAY))
        self.harvest(NOW + 61 * DAY)
        self.assertEqual(complete_from(), full_hour(NOW + 31 * DAY))

    def test_complete_from_follows_the_logs_and_the_setting(self) -> None:
        usagehours._settings_file().write_text(json.dumps({"cleanupPeriodDays": 200}))
        self.log("p/s.jsonl", rec(NOW - 100 * DAY, "old"))
        self.harvest()
        self.assertEqual(self.query("SELECT complete_from FROM harvest"), [(int(NOW - 100 * DAY) // HOUR * HOUR,)])

    def test_a_new_plan_adds_one_row_an_unknown_one_none(self) -> None:
        for step, plan in enumerate((None, "Max 5x", "Max 5x", None, "Max 20x", "Max 20x")):
            self.harvest(NOW + step * HOUR, plan=plan)
        self.assertEqual(self.query("SELECT plan, observed_at FROM plans ORDER BY observed_at"),
                         [("Max 5x", int(NOW) + HOUR), ("Max 20x", int(NOW) + 4 * HOUR)])

    def test_the_latest_plan_outlives_the_retention_and_older_ones_do_not(self) -> None:
        self.harvest(NOW, plan="Max 5x")
        self.harvest(NOW + HOUR, plan="Max 20x")
        for later, plan in ((401 * DAY, None), (402 * DAY, "Max 20x")):
            self.harvest(NOW + later, plan=plan)
            self.assertEqual(self.query("SELECT plan, observed_at FROM plans"), [("Max 20x", int(NOW) + HOUR)])


def full_hours(ts: float) -> int:
    return int(ts) // HOUR


class SeriesTests(HarvestTestCase):
    """The hourly series of the forecast, written from the table."""

    def series(self) -> dict:
        return json.loads(paths.session_history_file().read_text())

    def by_hour(self) -> dict:
        data = self.series()
        return {data["start_hour"] + i: v for i, v in enumerate(data["values"]) if v}

    def saved(self, start: int, values: list, generated_at: float = NOW - 3 * DAY) -> bytes:
        write_json_atomic(paths.session_history_file(),
                          {"generated_at": int(generated_at), "files": 3, "start_hour": start, "values": values})
        return paths.session_history_file().read_bytes()

    def test_the_weighted_sum_of_every_hour_up_to_now(self) -> None:
        path = self.log("p/s.jsonl", rec(H, "a"), rec(H + 1, "a"), rec(H + 2, "b"), rec(H + 2 * HOUR, "c"))
        with path.open("a") as handle:
            handle.write("not json\n")
        self.assertEqual(self.harvest(), "ok")
        data = self.series()
        self.assertEqual(data, {"generated_at": int(NOW), "start_hour": H // HOUR,
                                "values": [90.0, 0.0, 45.0] + [0.0] * (full_hours(NOW) - H // HOUR - 2), "detected": []})
        self.assertNotIn(SECRET, paths.session_history_file().read_text())

    def test_only_the_last_12_weeks(self) -> None:
        self.log("p/s.jsonl", rec(NOW - 85 * DAY, "old"), rec(NOW - 83 * DAY, "young"))
        self.harvest()
        self.assertEqual(self.by_hour(), {full_hours(NOW - 83 * DAY): 45.0})

    def test_written_again_only_after_the_next_collection(self) -> None:
        self.log("p/s.jsonl", rec(H, "a"))
        self.harvest()
        first = paths.session_history_file().read_bytes()
        self.assertEqual(self.harvest(NOW + 60), "fresh")
        self.assertEqual(paths.session_history_file().read_bytes(), first)
        self.log("p/s.jsonl", rec(NOW + 120, "b"), append=True)
        self.assertEqual(self.harvest(NOW + HOUR), "ok")
        self.assertEqual(self.series()["generated_at"], int(NOW) + HOUR)
        self.assertEqual(self.by_hour(), {H // HOUR: 45.0, full_hours(NOW): 45.0})

    def test_an_empty_table_leaves_the_file_byte_for_byte(self) -> None:
        before = self.saved(full_hours(NOW) - 100, [7.0] * 100)
        self.assertEqual(self.harvest(backlog=False), "pending")
        self.assertEqual(paths.session_history_file().read_bytes(), before)
        self.assertEqual(self.harvest(), "ok")
        self.assertEqual(self.harvest(NOW + 60), "fresh")
        self.assertEqual(paths.session_history_file().read_bytes(), before)

    def test_without_logs_no_file_appears(self) -> None:
        self.assertEqual(self.harvest(), "ok")
        self.assertFalse(paths.session_history_file().exists())

    def test_hours_before_the_table_stay_from_the_file(self) -> None:
        first = H // HOUR
        start = full_hours(NOW - 90 * DAY)
        values = [0.0] * (first + 3 - start)
        kept = full_hours(NOW - 60 * DAY)
        values[0] = 1.0  # older than 12 weeks
        values[kept - start] = 2.0
        values[first - start] = 3.0  # the table knows better
        values[first + 2 - start] = 4.0  # an hour of the table's time without a row
        self.saved(start, values)
        self.log("p/s.jsonl", rec(H, "a"))
        self.harvest()
        self.assertEqual(self.by_hour(), {kept: 2.0, first: 45.0})
        self.harvest(NOW + HOUR)
        self.assertEqual(self.by_hour(), {kept: 2.0, first: 45.0})

    def test_a_single_old_entry_drops_no_hour_of_the_file(self) -> None:
        # A resumed session carries entries from long ago, so the table begins far before its logs are complete.
        start = full_hours(NOW - 70 * DAY)
        gone, partly, grown = (full_hours(NOW - days * DAY) for days in (60, 40, 35))
        values = [0.0] * (full_hours(NOW) - start)
        values[gone - start], values[partly - start], values[grown - start] = 7.0, 100.0, 10.0
        self.saved(start, values)
        self.log("p/s.jsonl", rec(NOW - 100 * DAY, "stray"), rec(partly * HOUR, "rest"), rec(grown * HOUR, "more"))
        self.harvest()
        self.assertEqual(self.by_hour(), {gone: 7.0, partly: 100.0, grown: 45.0})

    def test_a_file_of_another_shape_is_replaced(self) -> None:
        self.log("p/s.jsonl", rec(H, "a"))
        for step, content in enumerate(({"start_hour": "x", "values": [1]}, {"start_hour": 1, "values": ["x"]}, [1])):
            with self.subTest(content=content):
                write_json_atomic(paths.session_history_file(), content)
                self.assertEqual(self.harvest(NOW + step * HOUR), "ok")
                self.assertEqual(self.by_hour(), {H // HOUR: 45.0})

    def test_the_series_can_be_written_alone(self) -> None:
        self.log("p/s.jsonl", rec(H, "a"))
        self.harvest()
        paths.session_history_file().unlink()
        with mock.patch.object(usagehours, "unique_usage", side_effect=AssertionError("logs read")):
            self.assertEqual(usagehours.refresh_changes(NOW), "ok")
        self.assertEqual(self.by_hour(), {H // HOUR: 45.0})
        with locking.exclusive(paths.changes_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            self.assertEqual(usagehours.refresh_changes(NOW + HOUR), "busy")
        self.assertEqual(self.series()["generated_at"], int(NOW))

    def test_a_failed_write_keeps_the_usage_and_is_made_up_in_the_same_hour(self) -> None:
        self.log("p/s.jsonl", rec(H, "a"))
        real = usagehours.write_json_atomic

        def full_disk(path, data):
            if path == paths.session_history_file():
                raise OSError("disk full")
            real(path, data)

        for before in (False, True):
            with self.subTest(file_from_before=before):
                now = NOW + before * HOUR
                with mock.patch.object(usagehours, "write_json_atomic", full_disk):
                    self.assertEqual(self.harvest(now), "failed")
                    self.assertEqual(self.harvest(now + 30), "failed")
                self.assertEqual(self.per_hour(), {H: one()})
                self.assertIn("bootstrap_error", json.loads(paths.collector_state_file().read_text()))
                self.assertEqual(self.harvest(now + 60), "ok")
                self.assertEqual(self.series()["generated_at"], int(now) + 60)
                self.assertNotIn("bootstrap_error", json.loads(paths.collector_state_file().read_text()))
                self.assertEqual(self.harvest(now + 90), "fresh")


class ProjectTests(HarvestTestCase):
    def folder(self, *parts: str) -> Path:
        path = self.home.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def projects(self, *cwds: object) -> list:
        self.log("p/s.jsonl", *[rec(H + i, f"m{i}", cwd=str(cwd)) for i, cwd in enumerate(cwds)])
        self.assertEqual(self.harvest(full=True), "ok")
        found = {row["cwd"]: row["project"] for row in self.rows()}
        return [found[str(cwd)] for cwd in cwds]

    def test_subfolder_worktree_and_deleted_worktree_are_one_project(self) -> None:
        repo = self.folder("code", "app")
        self.folder("code", "app", ".git", "worktrees", "wt")
        sub = self.folder("code", "app", "src", "deep")
        worktree = self.folder("code", "wt")
        (worktree / ".git").write_text(f"gitdir: {repo}/.git/worktrees/wt\n")
        relative = self.folder("code", "rel")
        (relative / ".git").write_text("gitdir: ../app/.git/worktrees/rel\n")
        gone = (self.home / "code" / "app.worktrees" / "old", repo / ".claude" / "worktrees" / "old")
        cwds = [*gone, sub, worktree, relative]
        for order in (cwds, cwds[::-1]):
            self.assertEqual(self.projects(*order), [str(repo)] * len(cwds))

    def test_a_deleted_folder_joins_a_project_stored_earlier(self) -> None:
        repo = self.folder("code", "app")
        self.folder("code", "app", ".git")
        self.projects(repo)
        gone = self.home / "code" / "app.worktrees" / "old"
        self.log("p/s.jsonl", rec(H + 5, "n", cwd=str(gone)))
        self.harvest(full=True)
        self.assertEqual({row["project"] for row in self.rows()}, {str(repo)})

    def test_neighbours_stay_apart_and_other_folders_stay_themselves(self) -> None:
        for name in ("one", "two"):
            self.folder("code", name, ".git")
        plain = self.folder("code", "plain")
        module = self.folder("code", "one", "sub")
        (module / ".git").write_text("gitdir: ../.git/modules/sub\n")
        self.assertEqual(self.projects(self.home / "code" / "one", self.home / "code" / "two", plain, module),
                         [str(self.home / "code" / "one"), str(self.home / "code" / "two"), str(plain), str(module)])

    def test_hidden_folder_in_home_and_home_is_no_container(self) -> None:
        hidden = self.folder(".tool", "inner")
        gone = self.home / "nowhere"
        self.assertEqual(self.projects(hidden, self.home, gone),
                         [str(self.home / ".tool"), str(self.home), str(gone)])

    def test_temp_folders_share_one_entry(self) -> None:
        repo = self.folder("code", "app")
        self.folder("code", "app", ".git")
        scratch = self.temp / "session-1234" / "scratch"
        scratch.mkdir(parents=True)
        (self.temp / "session-1234" / "clone" / ".git").mkdir(parents=True)
        wt = self.temp / "session-1234" / "wt"
        wt.mkdir()
        (wt / ".git").write_text(f"gitdir: {repo}/.git/worktrees/wt\n")
        self.log("p/s.jsonl", rec(H, "a", cwd=str(scratch)), rec(H + 1, "b", cwd=str(self.temp / "session-1234" / "clone")),
                 rec(H + 2, "c", cwd=str(wt), branch="w"))
        self.harvest()
        self.assertEqual({(r["cwd"], r["project"], r["responses"]) for r in self.rows()},
                         {("(temp)", "(temp)", 2), ("(temp)", str(repo), 1)})

    def test_an_unreadable_git_file_is_no_error(self) -> None:
        folder = self.folder("code", "locked")
        (folder / ".git").write_text("gitdir: /x/.git/worktrees/y\n")
        (folder / ".git").chmod(0)
        self.assertEqual(self.projects(folder), [str(folder)])

    def test_folders_outside_home_and_temp_are_not_touched(self) -> None:
        outside = "/Volumes/share/repo"
        seen = []
        real = os.stat

        def spy(path, *args, **kw):
            seen.append(str(path))
            return real(path, *args, **kw)

        with mock.patch("os.stat", spy):
            self.assertEqual(self.projects(outside), [outside])
        self.assertEqual([p for p in seen if p.startswith("/Volumes")], [])

    def test_a_history_before_the_first_collection_is_quiet(self) -> None:
        Store(paths.database_file()).record(Snapshot(NOW, "statusline", {}))
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            found = usagehours.project_usage([(NOW - DAY, NOW)], NOW, (), Config())
        self.assertEqual(found, [None])
        self.assertEqual(err.getvalue(), "")


class NeverStoredTests(HarvestTestCase):
    def test_no_message_text_and_no_session_id_reach_the_file(self) -> None:
        session = "0f1e2d3c-sessionid"
        scratch = self.temp / "claude" / session / "scratchpad"
        scratch.mkdir(parents=True)
        (scratch / "repo" / ".git").mkdir(parents=True)
        records = [rec(H, "a", cwd=str(scratch)), rec(H + 1, "b", cwd=str(scratch / "repo")),
                   rec(H + 2, "c", cwd=str(scratch / "gone"))]
        for record in records:
            record["sessionId"] = session
            record["message"]["content"] = [{"type": "tool_use", "input": {"command": SECRET}}]
        self.log(f"p/{session}.jsonl", *records)
        self.harvest()
        data = paths.database_file().read_bytes()
        self.assertNotIn(SECRET.encode(), data)
        self.assertNotIn(session.encode(), data)

    def test_lone_surrogate_and_long_names(self) -> None:
        self.log("p/s.jsonl", rec(H, "a", branch="x\ud800y", cwd=str(self.home / "a\ud800")),
                 rec(H, "b", branch="b" * 600))
        self.assertEqual(self.harvest(), "ok")
        self.assertEqual({row["branch"] for row in self.rows()}, {"x?y", "b" * 512})

    def test_hostile_names_survive_storing_and_reading(self) -> None:
        name = "<img src=x onerror=alert(1)>\u202e'; DROP TABLE names; --"
        self.log("p/s.jsonl", rec(H, "a", branch=name, cwd="/srv/" + name))
        self.harvest()
        self.assertEqual((self.rows()[0]["branch"], self.rows()[0]["project"]), (name, "/srv/" + name))


NAMES = ("geheimordner", "geheimzweig", "geheimrolle", "geheimskill", "geheimserver")
NAME_FIELDS = ("cwd", "project", "branch", "agent", "skill", "mcp")


def named(ts: float, msg_id: str, branch: str = "geheimzweig") -> dict:
    record = rec(ts, msg_id, branch=branch, cwd="/srv/geheimordner")
    record.update(effort="high", attributionAgent="geheimrolle", attributionSkill="geheimskill",
                  attributionMcpServer="geheimserver", entrypoint="cli")
    record["message"]["usage"] = dict(record["message"]["usage"], speed="fast")
    return record


class NameTestCase(HarvestTestCase):
    def assert_no_name_in_the_file(self) -> None:
        data = paths.database_file().read_bytes()
        self.assertEqual([n for n in NAMES if n.encode() in data], [])
        self.assertEqual([p.name for p in paths.data_dir().glob("history.sqlite3-*")], [])

    def assert_only_the_other_texts(self) -> None:
        for row in self.rows():
            self.assertEqual([row[c] for c in NAME_FIELDS], [None] * len(NAME_FIELDS))
            self.assertEqual((row["model"], row["effort"], row["speed"], row["entrypoint"]),
                             ("claude-opus-5-5", "high", "fast", "cli"))


class NamesOffTests(NameTestCase):
    def test_no_name_reaches_the_file_and_equal_rows_become_one(self) -> None:
        save_config(Config(collect_names=False))
        self.log("p/s.jsonl", named(H, "a"), named(H + 1, "b", branch="geheimzweig-zwei"), named(H + HOUR, "c"))
        self.assertEqual(self.harvest(), "ok")
        self.assert_no_name_in_the_file()
        self.assert_only_the_other_texts()
        self.assertEqual([(r["hour"], r["responses"]) for r in self.rows()], [(H, 2), (H + HOUR, 1)])
        self.assertEqual(self.per_hour(), {H: one(2), H + HOUR: one()})

    def test_no_name_with_a_damaged_config(self) -> None:
        paths.config_file().write_text('{"collect_names": false,')
        self.log("p/s.jsonl", named(H, "a"))
        self.assertEqual(self.harvest(), "ok")
        self.assert_no_name_in_the_file()

    def test_switched_off_while_the_logs_are_read(self) -> None:
        self.log("p/s.jsonl", named(H, "a"))
        real = usagehours._read

        def switching(*args):
            sums = real(*args)
            save_config(Config(collect_names=False))
            return sums

        with mock.patch.object(usagehours, "_read", switching):
            self.assertEqual(self.harvest(), "ok")
        self.assert_no_name_in_the_file()
        self.assertEqual(self.per_hour(), {H: one()})

    def test_a_full_run_takes_the_names_from_the_hours_it_replaces_only(self) -> None:
        log = self.log("p/s.jsonl", named(H, "a"))
        other = self.log("p/t.jsonl", named(H + HOUR, "b"), named(H + HOUR, "c"))
        self.harvest()
        save_config(Config(collect_names=False))
        other.write_text(json.dumps(named(H + HOUR, "b")) + "\n")  # this hour has shrunk and stays
        self.harvest(full=True)
        self.assertEqual({(r["hour"], r["branch"]) for r in self.rows()}, {(H, None), (H + HOUR, "geheimzweig")})
        self.assertEqual(self.per_hour(), {H: one(), H + HOUR: one(2)})


class ForgetNamesTests(NameTestCase):
    def test_names_leave_the_bytes_and_the_sums_stay(self) -> None:
        records = [named(H + i * HOUR + j, f"m{i}-{j}", branch=f"geheimzweig-{j}") for i in range(8) for j in range(30)]
        self.log("p/s.jsonl", *records)
        self.harvest(plan="Max 5x")
        before = self.per_hour()
        self.assertEqual(usagehours.forget_names(), "ok")
        self.assert_no_name_in_the_file()
        self.assert_only_the_other_texts()
        self.assertEqual(self.per_hour(), before)
        self.assertEqual(len(self.rows()), 8)
        self.assertEqual(sorted(t for (t,) in self.query("SELECT text FROM names")),
                         ["claude-opus-5-5", "cli", "fast", "high"])
        self.assertEqual(self.query("SELECT plan FROM plans"), [("Max 5x",)])

    def test_rows_that_differ_in_more_than_names_stay_apart(self) -> None:
        other = named(H, "b")
        other.update(effort="low", isSidechain=True)
        self.log("p/s.jsonl", named(H, "a"), other)
        self.harvest()
        self.assertEqual(usagehours.forget_names(), "ok")
        self.assertEqual(sorted((r["effort"], r["sidechain"], r["responses"]) for r in self.rows()),
                         [("high", 0, 1), ("low", 1, 1)])

    def stored_with_leftovers(self) -> list:
        """A history with names, its copy, a file set aside and what interrupted runs leave behind."""
        self.log("p/s.jsonl", named(H, "a"))
        self.harvest()
        historycopy.write_copy()
        save_config(Config(collect_names=False))
        raw = paths.database_file().read_bytes()
        folder = paths.data_dir()
        names = ["history-damaged.sqlite3", "history-damaged.sqlite3-journal", "history-damaged.sqlite3.new",
                 "history-copy.sqlite3.new", "history-copy.sqlite3.new-journal", "history.sqlite3.new",
                 "history.sqlite3.empty"]
        for name in names:
            (folder / name).write_bytes(raw)
        return names

    def assert_no_name_anywhere(self) -> None:
        for path in paths.data_dir().iterdir():
            self.assertNotIn(b"geheim", path.read_bytes(), path.name)

    def test_no_name_stays_in_any_file(self) -> None:
        names = self.stored_with_leftovers()
        self.assertEqual(app.forget_names()[0], 0)
        self.assert_no_name_anywhere()
        self.assertEqual([n for n in names if (paths.data_dir() / n).exists()], [])
        self.assertTrue(paths.history_copy_file().exists())

    def test_old_temporary_files_go_and_a_fresh_one_stays(self) -> None:
        save_config(Config(collect_names=False))
        folder = paths.data_dir()
        old, fresh = folder / ".tmp-old", folder / ".tmp-fresh"
        for path in (old, fresh):
            path.write_bytes(b"geheim")
        os.utime(old, (time.time() - 120,) * 2)
        self.assertEqual(app.forget_names()[0], 0)
        self.assertEqual((old.exists(), fresh.exists()), (False, True))

    def failing_insert(self) -> None:
        """An error after which SQLite has ended the transaction itself, as on a full disk."""
        with closing(sqlite3.connect(str(paths.database_file()))) as conn, conn:
            conn.execute("CREATE TRIGGER t BEFORE INSERT ON usage_hours BEGIN "
                         "SELECT RAISE(ROLLBACK, 'database or disk is full'); END")

    def test_a_rolled_back_transaction_keeps_its_cause(self) -> None:
        self.log("p/s.jsonl", named(H, "a"))
        self.harvest()
        self.failing_insert()
        with self.assertRaisesRegex(sqlite3.Error, "disk is full"):
            usagehours.forget_names()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.harvest(full=True), "failed")
        self.assertIn("disk is full", read_json(paths.collector_state_file())["bootstrap_error"])

    def test_a_copy_that_cannot_be_renewed_is_deleted_and_said(self) -> None:
        self.stored_with_leftovers()
        with mock.patch.object(historycopy, "write_copy", side_effect=OSError("disk full")):
            code, text = app.forget_names()
        self.assertEqual(code, 1)
        self.assertIn("disk full", text)
        self.assertFalse(paths.history_copy_file().exists())
        self.assert_no_name_anywhere()

    def test_the_logs_stay_unread_until_the_copy_is_written(self) -> None:
        self.stored_with_leftovers()
        real, free = historycopy.forget, []

        def forget(has_history: bool) -> None:
            with locking.exclusive(paths.usage_lock_file()) as held:
                free.append(held)
            real(has_history)

        with mock.patch.object(historycopy, "forget", forget), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            self.assertEqual(app.forget_names()[0], 0)
        self.assertEqual(free, [False])

    def test_without_a_history_no_file_stays(self) -> None:
        names = self.stored_with_leftovers()
        paths.database_file().unlink()
        # Whole but never collected: a damaged copy here would be set aside and kept.
        paths.history_copy_file().unlink()
        with closing(sqlite3.connect(str(paths.history_copy_file()))) as conn, conn:
            conn.execute("CREATE TABLE other (text)")
            conn.execute("INSERT INTO other VALUES ('geheim')")
        self.assertEqual(app.forget_names()[0], 0)
        self.assertEqual([n for n in names if (paths.data_dir() / n).exists()], [])
        self.assertFalse(paths.history_copy_file().exists())

    def test_a_damaged_history_is_healed_first(self) -> None:
        self.stored_with_leftovers()
        paths.database_file().write_bytes(b"geheim " * 1000)
        self.assertEqual(app.forget_names()[0], 0)
        self.assert_no_name_anywhere()
        self.assertEqual(len(self.rows()), 1)

    def test_a_held_lock_changes_nothing(self) -> None:
        self.log("p/s.jsonl", named(H, "a"))
        self.harvest()
        before = paths.database_file().read_bytes()
        save_config(Config(collect_names=False))
        with locking.exclusive(paths.usage_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            self.assertEqual(app.forget_names()[0], 1)
        self.assertEqual(paths.database_file().read_bytes(), before)

    def test_without_a_history_nothing_is_created(self) -> None:
        self.assertEqual(usagehours.forget_names(), "none")
        self.assertFalse(paths.database_file().exists())


class NoRoom:
    """A connection whose disk has no room for the second version of the file that `VACUUM` writes."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def __getattr__(self, name: str) -> object:
        return getattr(self._conn, name)

    def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
        if sql == "VACUUM":
            raise sqlite3.OperationalError("database or disk is full")
        return self._conn.execute(sql, *args)


def no_room():
    real = usagehours._open
    return mock.patch.object(usagehours, "_open", lambda: NoRoom(real()))


class FailedForgettingTests(NameTestCase):
    def names_stored(self) -> object:
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            return usagehours.names_stored()

    def test_the_names_count_as_stored_until_the_file_is_rebuilt(self) -> None:
        self.log("p/s.jsonl", named(H, "a"))
        self.harvest()
        historycopy.write_copy()
        save_config(Config(collect_names=False))
        with no_room():
            self.assertEqual(app.forget_names()[0], 1)
        paths.history_copy_file().unlink()  # it still has the names; the history has to tell by itself
        self.assertIs(self.names_stored(), True)
        self.assertEqual(self.harvest(NOW + HOUR), "ok")
        self.assertIs(self.names_stored(), True)
        self.assertEqual(app.forget_names()[0], 0)
        self.assertIs(self.names_stored(), False)
        for path in paths.data_dir().iterdir():
            self.assertNotIn(b"geheim", path.read_bytes(), path.name)

    def test_a_failed_rebuild_leaves_no_deleted_name_in_the_file(self) -> None:
        self.log("p/s.jsonl", *[named(H + i % 8 * HOUR, f"m{i}", branch=f"geheimzweig-{i}-" + "x" * 200)
                                for i in range(120)])
        self.harvest()
        with no_room(), self.assertRaises(sqlite3.OperationalError):
            usagehours.forget_names()
        self.assert_no_name_in_the_file()

    def test_a_file_set_aside_counts_whatever_the_history_is(self) -> None:
        for name in ("missing", "whole", "unreadable"):
            with self.subTest(name):
                paths.database_file().unlink(missing_ok=True)
                if name == "whole":
                    with closing(usagehours._open()):
                        pass
                elif name == "unreadable":
                    paths.database_file().write_bytes(b"not a database " * 100)
                paths.history_damaged_file().write_bytes(b"geheim " * 100)
                self.assertIs(self.names_stored(), True)
                paths.history_damaged_file().unlink()
        save_config(Config(collect_names=False))
        paths.history_damaged_file().write_bytes(b"geheim " * 100)
        # The unreadable history starts anew without a copy here, so what is set aside is the only source and stays.
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(app.forget_names()[0], 1)
        paths.history_damaged_file().unlink()
        self.assertEqual(app.forget_names()[0], 0)
        self.assertIs(self.names_stored(), False)

    def test_names_that_only_another_file_still_holds_count(self) -> None:
        self.log("p/s.jsonl", named(H, "a"))
        self.harvest()
        save_config(Config(collect_names=False))
        historycopy.write_copy()
        with_names = paths.history_copy_file().read_bytes()
        self.assertEqual(usagehours.forget_names(), "ok")  # as if stopped before the copy is written again
        self.assertIs(self.names_stored(), True)
        paths.history_copy_file().unlink()
        self.assertIs(self.names_stored(), False)
        for name in ("history.sqlite3.new", "history-copy.sqlite3.new", "history-damaged.sqlite3.new",
                     "history-copy.sqlite3"):
            with self.subTest(name):
                left = paths.data_dir() / name
                left.write_bytes(with_names)
                self.assertIs(self.names_stored(), True)
                self.assertEqual(app.forget_names()[0], 0)
                self.assertIs(self.names_stored(), False)


class NamesStoredTests(NameTestCase):
    def row(self, **values: int) -> None:
        with closing(usagehours._open()) as conn:
            columns = ", ".join(["hour", *values])
            conn.execute(f"INSERT INTO usage_hours ({columns}) VALUES ({', '.join('?' * (len(values) + 1))})",
                         (H, *values.values()))

    def test_any_single_name_column_counts(self) -> None:
        for column in NAME_FIELDS:
            with self.subTest(column):
                self.row(**{column: 1})
                self.assertIs(usagehours.names_stored(), True)
                with closing(usagehours._open()) as conn:
                    conn.execute("DELETE FROM usage_hours")

    def test_other_texts_are_no_names(self) -> None:
        self.row(model=1, effort=2, speed=3, entrypoint=4)
        self.assertIs(usagehours.names_stored(), False)

    def test_false_after_forgetting(self) -> None:
        self.log("p/s.jsonl", named(H, "a"))
        self.harvest()
        self.assertIs(usagehours.names_stored(), True)
        self.assertEqual(usagehours.forget_names(), "ok")
        self.assertIs(usagehours.names_stored(), False)

    def test_without_a_database_nothing_is_created(self) -> None:
        self.assertIs(usagehours.names_stored(), False)
        self.assertFalse(paths.database_file().exists())

    def test_without_the_table_it_is_false_and_quiet(self) -> None:
        Store(paths.database_file()).record(Snapshot(NOW, "statusline", {}))
        with closing(sqlite3.connect(str(paths.database_file()))) as conn:
            conn.execute("DROP TABLE IF EXISTS usage_hours")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertIs(usagehours.names_stored(), False)
        self.assertEqual(err.getvalue(), "")

    def test_an_unreadable_history_gives_none_and_says_why(self) -> None:
        paths.database_file().write_bytes(b"not a database " * 100)
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertIsNone(usagehours.names_stored())
        self.assertIn("could not read the names", err.getvalue())


class StatuslineTests(HarvestTestCase):
    def test_a_statusline_that_stores_during_the_transaction_loses_nothing(self) -> None:
        store = Store(paths.database_file())
        now = int(time.time())
        snapshot = Snapshot(now, "statusline", {"seven_day": Window("seven_day", 42.0, now + DAY)})
        done: dict = {}

        def record() -> None:
            started = time.monotonic()
            done["written"] = store.record(snapshot)
            done["seconds"] = time.monotonic() - started

        thread = threading.Thread(target=record)
        real = usagehours._prune

        def during(conn, now):
            thread.start()
            thread.join(0.2)
            done["waited"] = thread.is_alive()
            real(conn, now)

        self.log("p/s.jsonl", rec(H, "a"))
        with mock.patch.object(usagehours, "_prune", during):
            self.assertEqual(self.harvest(), "ok")
        thread.join(5)
        self.assertTrue(done["waited"])
        self.assertEqual(done["written"], 1)
        self.assertLess(done["seconds"], 0.5)
        self.assertEqual([s[1] for s in store.samples("seven_day")], [42.0])
        self.assertEqual(self.per_hour(), {H: one()})


class FindingTests(HarvestTestCase):
    """The search over the stored usage: what is left out, what is held and what reaches the series."""

    def store(self, gains, tokens, model=OPUS, fast=()) -> float:
        """Replace the history by this one; returns its end. `fast` holds tokens per hour used in fast mode."""
        end = T0 + len(gains) * HOUR
        samples = week_samples(gains)
        rows = [(hour, name, None, amount) for hour, name, amount in token_hours(tokens, model)]
        rows += [(hour, name, "fast", amount) for hour, name, amount in token_hours(list(fast), model)]
        with closing(usagehours._open()) as conn:
            conn.execute("BEGIN")
            for table in ("samples", "usage_hours", "harvest"):
                conn.execute(f"DELETE FROM {table}")
            conn.executemany("INSERT INTO samples (observed_at, window, used_pct, resets_at, source) "
                             "VALUES (?, 'seven_day', ?, ?, 'statusline')", samples)
            names = {text for row in rows for text in row[1:3] if text}
            conn.executemany("INSERT OR IGNORE INTO names (text) VALUES (?)", [(n,) for n in names])
            number = dict(conn.execute("SELECT text, id FROM names"))
            conn.executemany("INSERT INTO usage_hours (hour, model, speed, input_tokens, output_tokens, "
                             "cache_creation_tokens, cache_read_tokens, thinking_tokens, responses) "
                             "VALUES (?, ?, ?, ?, 0, 0, 0, 0, 1)",
                             [(hour * HOUR, number[m], number.get(speed), round(amount * 1e6))
                              for hour, m, speed, amount in rows])
            conn.execute("INSERT INTO harvest VALUES (1, ?, ?)", (end, T0))
            conn.execute("COMMIT")
        return end

    def halved(self, seed: int = 1) -> float:
        return self.store(*trajectory(seed, 49, lambda d: .5 if 28 <= d < 42 else 1.0))

    def detected(self) -> list:
        return json.loads(paths.session_history_file().read_text())["detected"]

    def findings(self) -> list:
        return self.query("SELECT start_at, end_at, factor FROM findings")

    def test_a_finished_cheaper_period_is_held_and_listed_with_full_hours(self) -> None:
        now = self.halved()
        self.assertEqual(usagehours.refresh_changes(now), "ok")
        (entry,) = self.detected()
        self.assertEqual(changes.read_detected({"detected": [entry]}), [entry])
        self.assertEqual((entry["start"] % HOUR, entry["end"] % HOUR, entry["running"]), (0, 0, False))
        self.assertTrue(.42 <= entry["factor"] <= .58, entry)
        ((start, end, factor),) = self.findings()
        self.assertEqual((start, end, round(factor, 4)), (entry["start"], entry["end"], entry["factor"]))

    def test_the_announced_periods_change_nothing(self) -> None:
        now = self.halved()
        during = (metering.Period(T0 + 30 * DAY, T0 + 40 * DAY, 0.5),)
        listed = []
        for switch in (True, False):
            save_config(Config(announced_periods=switch))
            with mock.patch.object(metering, "ANNOUNCED", during):
                usagehours.refresh_changes(now)
            listed.append(self.detected())
        self.assertEqual(listed[0], listed[1])
        self.assertEqual(len(listed[0]), 1)

    def test_fast_mode_costs_no_percent_and_sonnet_weighs_less(self) -> None:
        for seed in SEEDS:
            gains, tokens = trajectory(seed, 33)
            extra = [t if h >= 28 * 24 else 0 for h, t in enumerate(tokens)]
            sonnet = trajectory(seed, 38, more=lambda d: 1.8 if d >= 28 else 1.0)
            for name, args in (("fast", (gains, tokens, OPUS, extra)),
                               ("sonnet", (*sonnet, lambda d: SONNET if d >= 28 else OPUS))):
                with self.subTest(seed=seed, name=name):
                    usagehours.refresh_changes(self.store(*args))
                    self.assertEqual([e for e in self.detected() if e["running"]], [])

    def values(self) -> dict:
        return json.loads(paths.percent_value_file().read_text())

    def test_the_values_are_written_with_the_series(self) -> None:
        now = self.halved()
        usagehours.refresh_changes(now)
        saved = self.values()
        self.assertEqual(saved["generated_at"], int(now))
        self.assertEqual({r["changed"] for r in saved["weeks"]}, {None, "more"})
        # Tokens without the model weight: 360 million a week for 60 points, 12 where the tariff was halved.
        self.assertTrue(5 < saved["usual"] < 7, saved["usual"])

    def test_fast_mode_is_no_part_of_the_values(self) -> None:
        gains, tokens = trajectory(1, 21)
        usagehours.refresh_changes(self.store(gains, tokens))
        plain = self.values()
        usagehours.refresh_changes(self.store(gains, tokens, fast=tokens))
        self.assertEqual(self.values()["weeks"], plain["weeks"])

    def test_switched_off_the_values_stay_and_nothing_is_marked_or_split(self) -> None:
        # Off the week borders, so that the finding splits weeks.
        now = self.store(*trajectory(1, 49, lambda d: .5 if 31 <= d < 45 else 1.0))
        usagehours.refresh_changes(now)
        marked = self.values()
        save_config(Config(detected_periods=False))
        usagehours.refresh_changes(now + 60)
        plain = self.values()
        self.assertEqual({r["changed"] for r in plain["weeks"]}, {None})
        resets = [r["reset"] for r in plain["weeks"]]
        self.assertEqual(len(resets), len(set(resets)))
        self.assertLess(len(resets), len(marked["weeks"]))
        self.assertEqual(plain["course"][:-20], marked["course"][:-20])

    def test_values_that_were_not_written_are_made_up_in_the_same_hour(self) -> None:
        self.log("p/s.jsonl", rec(NOW - 10, "one"))
        self.assertEqual(self.harvest(NOW), "ok")
        paths.percent_value_file().unlink()
        self.assertEqual(self.harvest(NOW + 60), "ok")
        self.assertEqual(self.values()["generated_at"], int(NOW + 60))
        self.assertEqual(self.harvest(NOW + 120), "fresh")

    def test_a_failing_evaluation_keeps_the_series_and_is_made_up(self) -> None:
        self.log("p/s.jsonl", rec(NOW - 10, "one"))
        with mock.patch.object(changes, "percent_values", side_effect=ZeroDivisionError("broken values")):
            self.assertEqual(self.harvest(NOW), "failed")
        self.assertTrue(paths.session_history_file().exists())
        self.assertEqual(self.harvest(NOW + 60), "ok")
        self.assertTrue(paths.percent_value_file().exists())

    def test_a_finding_survives_a_run_that_stops_after_the_transaction(self) -> None:
        now = self.halved()
        with mock.patch.object(usagehours, "write_json_atomic", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                usagehours.refresh_changes(now)
        held = self.findings()
        self.assertEqual(len(held), 1)
        with closing(sqlite3.connect(str(paths.database_file()))) as conn, conn:
            conn.execute("DELETE FROM usage_hours WHERE hour > ?", (T0 + DAY,))  # the search finds nothing now
        usagehours.refresh_changes(now + 6 * HOUR)
        self.assertEqual([(e["start"], e["end"]) for e in self.detected()], [held[0][:2]])

    def test_switched_off_nothing_is_listed_and_the_findings_stay(self) -> None:
        now = self.halved()
        usagehours.refresh_changes(now)
        listed, held = self.detected(), self.findings()
        save_config(Config(detected_periods=False))
        usagehours.refresh_changes(now + HOUR)
        self.assertEqual((self.detected(), self.findings()), ([], held))
        save_config(Config())
        with mock.patch.object(changes, "search_all", return_value=[]):
            usagehours.refresh_changes(now + 2 * HOUR)
        self.assertEqual(self.detected(), listed)

    def test_a_failing_search_keeps_usage_and_series_and_is_noted(self) -> None:
        self.halved()
        now = T0 + 49 * DAY
        usagehours.refresh_changes(now)
        listed = self.detected()
        self.log("p/s.jsonl", rec(now + 10, "new"))
        with mock.patch.object(changes, "update", side_effect=ZeroDivisionError("broken search")):
            self.assertEqual(self.harvest(now + HOUR), "failed")
        self.assertIn("broken search", json.loads(paths.collector_state_file().read_text())["bootstrap_error"])
        self.assertIn(one(), self.per_hour().values())
        series = json.loads(paths.session_history_file().read_text())
        self.assertEqual((series["generated_at"], series["values"][-2]), (now + HOUR, 45.0))
        self.assertEqual(series["detected"], listed)


class OwnEntrySearchTests(HarvestTestCase):
    """Own entries in the search over the stored usage, and what they do to the held findings."""

    store = FindingTests.store
    halved = FindingTests.halved
    detected = FindingTests.detected
    findings = FindingTests.findings
    values = FindingTests.values

    def own(self, first_day: float, to_day: "float | None", factor: "float | None" = None,
            ignore: bool = False) -> None:
        ownentries.add(ownentries.Entry(T0 + int(first_day * DAY), None if to_day is None else
                                        T0 + int(to_day * DAY), factor, ignore))

    def converting(self, now: float) -> list:
        return [(p.start, p.end, p.factor) for p in forecasts.effective_periods(Config(), now).converting]

    def test_the_search_does_not_find_a_period_again_across_an_own_entry(self) -> None:
        def touching(periods: list) -> list:    # the 14 days; chance findings elsewhere are no matter
            return [p for p in periods if p[0] < T0 + 42 * DAY and T0 + 28 * DAY < p[1]]

        for seed in SEEDS:
            now = self.halved(seed)
            for name, days in (("first seven", (28, 35)), ("middle four", (33, 37)), ("last seven", (35, 42))):
                with self.subTest(seed=seed, entry=name):
                    paths.metering_file().unlink(missing_ok=True)
                    usagehours.refresh_changes(now)
                    self.assertEqual(len(touching(self.findings())), 1)    # held before the entry comes
                    self.own(*days, 0.5)
                    usagehours.refresh_changes(now)
                    self.assertEqual(touching(self.findings()), [])
                    listed = [(e["start"], e["end"]) for e in self.detected() if not e["running"] and e["factor"] < 1]
                    self.assertEqual(touching(listed), [])
                    self.assertEqual(touching(self.converting(now)),
                                     [(T0 + days[0] * DAY, T0 + days[1] * DAY, 0.5)])
            paths.database_file().unlink()

    def test_a_lasting_entry_like_the_running_find_makes_it_vanish(self) -> None:
        now = self.store(*trajectory(1, 35, lambda d: .5 if d >= 28 else 1.0))
        usagehours.refresh_changes(now)
        self.assertEqual([e["running"] for e in self.detected()], [True])
        self.own(28, None, 0.5)
        usagehours.refresh_changes(now)
        self.assertEqual(self.detected(), [])

    def test_a_lasting_entry_drops_the_findings_that_end_after_its_start(self) -> None:
        now = self.halved()
        usagehours.refresh_changes(now)
        ((_, end, _),) = held = self.findings()
        with mock.patch.object(changes, "search_all", return_value=[]):    # only what is held can be listed
            ownentries.add(ownentries.Entry(end, None, 2.0))                # begins where the finding ends
            usagehours.refresh_changes(now)
            self.assertEqual(self.findings(), held)
            ownentries.remove(end)
            for change in (lambda: self.own(30, None, 2.0), lambda: ownentries.remove(T0 + 30 * DAY)):
                with self.subTest(change=change):
                    with closing(usagehours._open()) as conn:
                        conn.execute("DELETE FROM findings")
                        conn.execute("INSERT INTO findings VALUES (?, ?, ?)", held[0])
                    change()
                    usagehours.refresh_changes(now)
                    self.assertEqual(self.findings(), [])
                    self.assertEqual(self.detected(), [])
            with closing(usagehours._open()) as conn:
                conn.execute("INSERT INTO findings VALUES (?, ?, ?)", held[0])
            usagehours.refresh_changes(now)                                 # nothing changed any more
            self.assertEqual(self.findings(), held)

    def test_switched_off_the_findings_stay_until_it_is_on_again(self) -> None:
        now = self.halved()
        usagehours.refresh_changes(now)
        held = self.findings()
        save_config(Config(detected_periods=False))
        self.own(30, None, 2.0)
        usagehours.refresh_changes(now)
        self.assertEqual(self.findings(), held)
        save_config(Config())
        with mock.patch.object(changes, "search_all", return_value=[]):
            usagehours.refresh_changes(now)
        self.assertEqual(self.findings(), [])

    def test_a_damaged_file_leaves_the_findings_as_they_are(self) -> None:
        now = self.halved()
        usagehours.refresh_changes(now)
        self.own(1, None, 2.0)
        usagehours.refresh_changes(now)
        held = self.findings()
        paths.metering_file().write_text("{")
        with mock.patch.object(changes, "update", return_value=([], [])):    # without the entries it finds other things
            usagehours.refresh_changes(now)
        self.assertEqual(self.findings(), held)

    def test_an_ignored_finding_stays_held_and_is_not_reported(self) -> None:
        now = self.halved()
        usagehours.refresh_changes(now - 3 * DAY)    # younger than seven days: it could still be replaced
        held, listed = self.findings(), self.detected()
        before = self.converting(now)
        self.own(30, 32, ignore=True)
        usagehours.refresh_changes(now - 3 * DAY)
        self.assertEqual((self.findings(), self.detected()), (held, listed))
        self.assertEqual(self.converting(now), before)
        self.assertEqual({r["changed"] for r in self.values()["weeks"]}, {None})
        self.assertIsNone(usagehours.current_percent_change(Config(), T0 + 35 * DAY, now - 3 * DAY))

    def test_the_hours_of_an_entry_are_no_part_of_the_search(self) -> None:
        now = self.store(*trajectory(1, 35, lambda d: .5 if d >= 28 else 1.0))
        self.own(28, 36, ignore=True)
        usagehours.refresh_changes(now)
        self.assertEqual(self.detected(), [])

    def test_a_find_before_an_entry_that_reaches_now_is_not_running(self) -> None:
        now = self.store(*trajectory(1, 49, lambda d: .5 if 28 <= d < 40 else 1.0))
        self.own(40, 50, ignore=True)
        usagehours.refresh_changes(now)
        self.assertEqual([e["running"] for e in self.detected()], [False])

    def test_an_own_entry_is_made_up_in_the_same_hour(self) -> None:
        self.log("p/s.jsonl", rec(NOW - 10, "one"))
        self.assertEqual(self.harvest(NOW), "ok")
        self.assertEqual(self.harvest(NOW + 60), "fresh")
        ownentries.add(ownentries.Entry(H, None, 2.0))
        os.utime(paths.metering_file(), (NOW + 90, NOW + 90))
        self.assertEqual(self.harvest(NOW + 120), "ok")
        self.assertEqual(self.harvest(NOW + 180), "fresh")


class RootTestCase(HarvestTestCase):
    """The log folders as `log_roots` finds them, under a home of their own."""

    def setUp(self) -> None:
        super().setUp()
        found = mock.patch("tokentempo.sessionlogs.log_roots", LOG_ROOTS)
        found.start()
        self.addCleanup(found.stop)
        env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.standard = self.home / ".claude"
        self.own = self.home / "own"
        self.foreign = self.home / "foreign"

    def used(self, folder: Path, hour: int, count: int = 1) -> None:
        """`count` responses in the hour `hour` of the last ten, in a log below `folder`."""
        records = [rec(H + hour * HOUR + i, f"{folder.name}-{hour}-{i}") for i in range(count)]
        self.log(str(folder / "projects" / "p" / f"{hour}.jsonl"), *records)

    def run_at(self, hour: int, backlog: bool = True, **kw: object) -> str:
        return usagehours.harvest(H + hour * HOUR + 1800, backlog=backlog, places=self.places, **kw)

    def responses(self) -> int:
        return self.query("SELECT COALESCE(SUM(responses), 0) FROM usage_hours")[0][0]

    def state(self) -> tuple:
        return self.query("SELECT last_success, complete_from FROM harvest")[0]

    def stored_roots(self) -> set:
        return {row[0] for row in self.query("SELECT path FROM harvest_roots")}

    def resolved(self, *folders: Path) -> set:
        return {str((folder / "projects").resolve()) for folder in folders}


class RememberedFolderTests(RootTestCase):
    def test_a_run_without_the_variable_reads_the_remembered_folder(self) -> None:
        remember_claude_dir(self.own)
        for hour in range(10):
            self.used(self.own, hour)
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            if hour % 2 == 0:
                os.environ["CLAUDE_CONFIG_DIR"] = str(self.own)  # the collector, then the app without it
            self.assertEqual(self.run_at(hour), "ok")
        self.assertEqual(self.responses(), 10)

    def test_the_variable_of_another_account_adds_nothing(self) -> None:
        remember_claude_dir(self.own)
        for hour in range(10):
            self.used(self.own, hour)
            self.used(self.foreign, hour, count=2)  # would show in the sum
            if hour % 2:
                os.environ["CLAUDE_CONFIG_DIR"] = str(self.foreign)
            else:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            self.assertEqual(self.run_at(hour), "ok")
        self.assertEqual(self.responses(), 10)

    def test_a_run_before_setup_knew_the_folder_is_made_up_for(self) -> None:
        for hour in range(10):
            self.used(self.own if hour >= 3 else self.standard, hour)
        self.assertEqual(self.run_at(7), "ok")  # the collector after an upgrade, nothing remembered yet
        self.assertEqual(self.responses(), 3)
        remember_claude_dir(self.own)
        self.assertEqual(self.run_at(9), "ok")
        self.assertEqual(self.responses(), 10)

    def test_nothing_is_read_while_the_folder_cannot_be_reached(self) -> None:
        remember_claude_dir(self.own)
        self.used(self.standard, 0)
        self.used(self.own, 0)
        self.assertEqual(self.run_at(0), "ok")
        before = self.state()
        saved = paths.session_history_file().read_text()
        for hour in range(1, 6):
            self.used(self.own, hour)
        away = self.home / "unplugged"
        self.own.rename(away)
        self.used(self.standard, 5)
        self.assertEqual(self.run_at(5), "unreachable")
        self.assertEqual((self.state(), self.responses()), (before, 2))
        self.assertEqual(paths.session_history_file().read_text(), saved)
        away.rename(self.own)
        self.assertEqual(self.run_at(6), "ok")
        self.assertEqual(self.responses(), 8)

    def test_a_folder_that_may_not_be_listed_is_not_reachable(self) -> None:
        remember_claude_dir(self.own)
        self.used(self.own, 0)
        for locked in (self.own, self.own / "projects"):
            with self.subTest(locked=locked.name):
                locked.chmod(0)
                try:
                    self.assertEqual(self.run_at(0), "unreachable")
                finally:
                    locked.chmod(0o755)
        refused = mock.patch("os.scandir", side_effect=PermissionError("refused"))
        with refused:
            self.assertEqual(self.run_at(0), "unreachable")

    def test_a_folder_without_projects_is_reachable(self) -> None:
        remember_claude_dir(self.own)
        self.own.mkdir()
        self.used(self.standard, 0)
        self.assertEqual(self.run_at(0), "ok")
        self.assertEqual(self.responses(), 1)


class ReadFolderTests(RootTestCase):
    def test_the_stored_folders_are_those_of_the_last_successful_run(self) -> None:
        self.used(self.standard, 0)
        self.used(self.own, 0)
        remember_claude_dir(self.own)
        self.run_at(0)
        self.assertEqual(self.stored_roots(), self.resolved(self.standard, self.own))
        remember_claude_dir(self.standard)
        self.run_at(1)
        self.assertEqual(self.stored_roots(), self.resolved(self.standard))

    def test_a_folder_that_was_missing_counts_as_new_again(self) -> None:
        second = self.home / ".config" / "claude"
        self.used(self.standard, 0)
        self.used(second, 0)
        self.run_at(0)
        second.rename(self.home / "away")
        self.run_at(1)
        (self.home / "away").rename(second)
        self.log(str(second / "projects" / "p" / "old.jsonl"), rec(H - 5 * HOUR, "old"))
        self.assertEqual(self.run_at(2), "ok")
        self.assertEqual(self.responses(), 3)

    def test_a_new_folder_without_backlog_waits(self) -> None:
        self.used(self.standard, 0)
        self.run_at(0)
        before = self.state()
        self.used(self.own, 0)
        remember_claude_dir(self.own)
        self.assertEqual(self.run_at(0, backlog=False), "fresh")
        self.assertEqual(self.run_at(1, backlog=False), "pending")
        self.assertEqual((self.state(), self.responses()), (before, 1))

    def test_a_new_folder_is_read_in_the_same_hour(self) -> None:
        self.used(self.standard, 0)
        self.run_at(0)
        self.used(self.own, 0)
        remember_claude_dir(self.own)
        self.assertEqual(self.run_at(0), "ok")
        self.assertEqual(self.responses(), 2)

    def test_complete_from_is_computed_as_in_a_first_run(self) -> None:
        self.used(self.standard, 5)
        self.run_at(5)
        self.assertEqual(self.state()[1], H + 5 * HOUR)
        self.used(self.own, 1)
        remember_claude_dir(self.own)
        self.run_at(6)
        self.assertEqual(self.state()[1], H + HOUR)

    def test_reading_everything_again_without_a_new_folder_keeps_complete_from(self) -> None:
        self.used(self.standard, 5)
        self.run_at(5)
        self.used(self.standard, 1)
        self.assertEqual(self.run_at(6, full=True), "ok")
        self.assertEqual(self.state()[1], H + 5 * HOUR)

    def test_a_stand_without_stored_folders_is_read_once_in_full(self) -> None:
        self.used(self.standard, 0)
        self.run_at(0)
        with closing(sqlite3.connect(str(paths.database_file()))) as conn, conn:
            conn.execute("DELETE FROM harvest_roots")
        self.log(str(self.standard / "projects" / "p" / "old.jsonl"), rec(H - 30 * HOUR, "old"))
        self.assertEqual(self.run_at(0), "ok")
        self.assertEqual(self.responses(), 2)
        self.assertEqual(self.run_at(0), "fresh")


if __name__ == "__main__":
    unittest.main()
