"""The copy of the history and the way back to it: what heals, what is left alone, what never stays behind."""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from helpers import DAMAGE_KINDS, damage_file, fill_samples, locked_history
from test_usagehours import H, HOUR, NOW, HarvestTestCase, rec
from tokentempo import app, historycopy, locking, paths, store, usagehours
from tokentempo.config import Config, load_config
from tokentempo.i18n import Translator, detect_language
from tokentempo.jsonio import read_json, write_json_atomic
from tokentempo.store import Store, is_damaged

SRC = str(Path(__file__).resolve().parent.parent / "src")
WRITER = """
import sqlite3, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from tokentempo.store import Store
end = time.time() + float(sys.argv[3])
while time.time() < end:
    try:
        conn = Store(Path(sys.argv[2])).connect()
        try:
            with conn:
                conn.execute("INSERT INTO samples (observed_at, window, used_pct, resets_at, source) "
                             "VALUES (1, 'race', 1, 2, 'race')")
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    time.sleep(0.005)
"""


class CopyTestCase(HarvestTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.db = paths.database_file()
        self.copy = paths.history_copy_file()
        self.aside = paths.history_damaged_file()

    def collected(self, copy: bool = True) -> None:
        """A collected history with enough pages to damage, and its copy."""
        self.log("p/s.jsonl", *[rec(H - i * HOUR, f"m{i}", branch=f"geheimzweig-{i}") for i in range(200)])
        self.assertEqual(self.harvest(), "ok")
        fill_samples(self.db)
        if copy:
            historycopy.write_copy()

    def heal(self, now: float = NOW) -> str:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            historycopy.heal(now)
        return err.getvalue()

    def forget(self) -> tuple:
        write_json_atomic(paths.config_file(), {"collect_names": False})
        with contextlib.redirect_stderr(io.StringIO()):
            return app.forget_names()

    def samples(self, path: Path = None) -> int:
        with closing(sqlite3.connect(str(path or self.db))) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            return conn.execute("SELECT COUNT(*) FROM samples WHERE window = 'seven_day'").fetchone()[0]

    def within(self, seconds: float, call: object) -> None:
        """Fail instead of hanging the suite when `call` waits for a lock for ever."""
        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        thread.join(seconds)
        self.assertFalse(thread.is_alive(), "still waiting for the lock")

    def note(self) -> object:
        return (read_json(paths.collector_state_file(), default={}) or {}).get("history_restored")

    def assert_private(self, *files: Path) -> None:
        for path in files:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)

    def data_files(self) -> list:
        return sorted(p.name for p in paths.data_dir().iterdir())


class CopyTests(CopyTestCase):
    def test_the_copy_is_whole_and_private(self) -> None:
        self.collected()
        self.assertEqual(self.samples(self.copy), 2000)
        self.assert_private(self.copy)
        self.assertNotIn("history-copy.sqlite3.new", self.data_files())

    def test_a_damaged_history_does_not_replace_the_copy(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        with closing(sqlite3.connect(str(self.db))) as conn:
            page = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'samples'").fetchone()[0]
        # A page the backup carries over as it is.
        raw = bytearray(self.db.read_bytes())
        raw[(page - 1) * 4096:(page - 1) * 4096 + 8] = b"\x0d\x00\x00\x00\x00\x00\x00\x00"
        self.db.write_bytes(bytes(raw))
        self.assertTrue(is_damaged(self.db))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            historycopy.refresh()
        self.assertIn("could not copy the history", err.getvalue())
        self.assertEqual(self.copy.read_bytes(), before)
        self.assertNotIn("history-copy.sqlite3.new", self.data_files())

    def test_a_lock_does_not_hang_the_copy(self) -> None:
        self.collected(copy=False)
        with locked_history(self.db), mock.patch.object(historycopy, "WAIT_SECONDS", 0.2), \
             contextlib.redirect_stderr(io.StringIO()) as err:
            self.within(5, historycopy.refresh)
        self.assertIn("locked", err.getvalue())
        self.assertFalse(self.copy.exists())


class HealTests(CopyTestCase):
    def test_every_damage_is_healed_from_the_copy(self) -> None:
        self.collected()
        good = self.db.read_bytes()
        for kind in DAMAGE_KINDS:
            with self.subTest(kind):
                self.db.write_bytes(good)
                damage_file(self.db, kind)
                broken = self.db.read_bytes()
                self.assertTrue(is_damaged(self.db))
                self.assertEqual(self.heal(), "")
                self.assertEqual(self.samples(), 2000)
                self.assertEqual(self.aside.read_bytes(), broken)
                self.assertEqual(self.note(), {"at": int(NOW), "from_copy": True})
                self.assert_private(self.db, self.aside)
                self.assertEqual([n for n in self.data_files() if n.endswith((".new", ".empty", "-journal"))], [])

    def test_without_a_usable_copy_the_history_starts_anew(self) -> None:
        self.collected()
        for name in ("missing", "damaged"):
            with self.subTest(name):
                damage_file(self.db, "garbage")
                if name == "missing":
                    self.copy.unlink()
                else:
                    self.copy.write_bytes(b"not a database " * 100)
                self.heal()
                self.assertEqual(self.samples(), 0)
                self.assertEqual(self.note(), {"at": int(NOW), "from_copy": False})

    def test_a_missing_an_empty_and_an_uncollected_history_come_back(self) -> None:
        self.collected()
        for name in ("missing", "empty", "uncollected"):
            with self.subTest(name):
                self.db.unlink()
                if name == "empty":
                    self.db.write_bytes(b"")
                elif name == "uncollected":
                    with closing(sqlite3.connect(str(self.db))) as conn, conn:
                        conn.execute("CREATE TABLE samples (id INTEGER)")
                self.heal()
                self.assertEqual(self.samples(), 2000)
                self.assertFalse(self.aside.exists())
                self.assert_private(self.db)

    def test_without_a_copy_nothing_is_created(self) -> None:
        self.heal()
        self.assertFalse(self.db.exists())
        self.assertIsNone(self.note())

    def test_a_whole_a_locked_and_a_closed_history_are_left_alone(self) -> None:
        self.collected()
        with closing(sqlite3.connect(str(self.db))) as conn, conn:
            conn.execute("DELETE FROM samples")
        before = self.db.read_bytes()
        self.assertEqual(self.heal(), "")
        with locked_history(self.db), mock.patch.object(store, "READ_WAIT_SECONDS", 0.05):
            self.assertEqual(self.heal(), "")
        self.db.chmod(0)
        try:
            self.assertEqual(self.heal(), "")
        finally:
            self.db.chmod(0o600)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertIsNone(self.note())
        self.assertFalse(self.aside.exists())

    def test_a_writer_that_keeps_the_file_does_not_hang_the_healing(self) -> None:
        self.collected()
        self.db.write_bytes(b"")
        with closing(sqlite3.connect(str(self.db), isolation_level=None)) as holder:
            holder.execute("BEGIN IMMEDIATE")
            with mock.patch.object(historycopy, "WAIT_SECONDS", 0.2), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                self.within(5, lambda: historycopy.heal(NOW))
            self.assertIn("could not restore the history", err.getvalue())
        self.assertIsNone(self.note())

    def test_a_held_usage_lock_skips_the_healing(self) -> None:
        self.collected()
        damage_file(self.db, "garbage")
        with locking.exclusive(paths.usage_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            self.heal()
        self.assertTrue(is_damaged(self.db))

    def test_a_journal_left_behind_does_not_hide_the_damage(self) -> None:
        self.collected()
        damage_file(self.db, "garbage")
        self.db.with_name(self.db.name + "-journal").write_bytes(b"old journal " * 100)
        self.assertEqual(self.heal(), "")
        self.assertEqual(self.samples(), 2000)

    def test_a_journal_does_not_reach_the_new_file(self) -> None:
        self.collected()
        damage_file(self.db, "garbage")
        journal = self.db.with_name(self.db.name + "-journal")
        real_backup, real_replace = historycopy._backup, os.replace
        history = self.db.resolve()
        seen = []

        def backup(source, target):
            if target == self.db.resolve():  # a writer gets in while the way in place fails
                journal.write_bytes(b"late journal " * 100)
                raise sqlite3.DatabaseError("file is not a database")
            real_backup(source, target)

        def replace(source, target):
            if Path(target) == self.db.resolve():
                seen.append(journal.exists())
            real_replace(source, target)

        # As if SQLite could not deal with the journal of this file.
        with mock.patch.object(historycopy, "_is_broken", lambda path: path == history), \
             mock.patch.object(historycopy, "_backup", backup), mock.patch.object(historycopy.os, "replace", replace):
            self.assertEqual(self.heal(), "")
        self.assertEqual(seen, [False])
        self.assertEqual(self.aside.with_name(self.aside.name + "-journal").read_bytes(), b"late journal " * 100)
        self.assertEqual(self.samples(), 2000)

    def test_a_symlink_stays_a_symlink(self) -> None:
        self.collected()
        target = Path(self._work.name) / "elsewhere.sqlite3"
        os.replace(self.db, target)
        self.db.symlink_to(target)
        damage_file(self.db, "garbage")
        self.heal()
        self.assertTrue(self.db.is_symlink())
        self.assertEqual(self.samples(target), 2000)

    def test_a_failing_healing_never_raises(self) -> None:
        self.collected()
        damage_file(self.db, "garbage")
        with mock.patch.object(historycopy.shutil, "copyfileobj", side_effect=OSError("disk full")):
            self.assertIn("could not restore the history: disk full", self.heal())
        self.assertTrue(is_damaged(self.db))

    def test_writers_at_the_same_time_leave_a_whole_file(self) -> None:
        self.collected()
        good = self.db.read_bytes()
        for kind in ("garbage", "pages"):
            with self.subTest(kind):
                self.db.write_bytes(good)
                damage_file(self.db, kind)
                writers = [subprocess.Popen([sys.executable, "-c", WRITER, SRC, str(self.db), "1.5"])
                           for _ in range(3)]
                time.sleep(0.4)
                self.heal()
                for writer in writers:
                    writer.wait(timeout=30)
                self.assertEqual(self.samples(), 2000)


class PendingHealTests(CopyTestCase):
    """Until the healing has happened, nothing may be written over what it would bring back."""

    GONE = ("missing", "empty", "uncollected")

    def lose(self, how: str) -> None:
        self.db.unlink(missing_ok=True)
        if how == "empty":
            self.db.write_bytes(b"")
        elif how == "uncollected":
            Store(self.db).connect().close()

    def fails(self, times: int = 1):
        """The first `times` attempts to restore fail."""
        real, calls = historycopy._backup, []

        def backup(source: Path, target: Path) -> None:
            calls.append(1)
            if len(calls) <= times:
                raise sqlite3.OperationalError("database or disk is full")
            real(source, target)

        return mock.patch.object(historycopy, "_backup", backup)

    def collect(self, now: float = NOW) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            app.collect(config=Config(), now=now)

    def bootstrap(self, now: float = NOW) -> str:
        with contextlib.redirect_stderr(io.StringIO()):
            return app.bootstrap(now=now)

    def error(self) -> object:
        return (read_json(paths.collector_state_file(), default={}) or {}).get("bootstrap_error")

    def assert_refused(self, before: bytes) -> str:
        cache = paths.costs_cache_file()
        cache.write_text("{}")
        code, text = self.forget()
        start = Translator(detect_language(load_config().language))("forget.failed", error="")
        self.assertEqual(code, 1)
        self.assertIn(start.split(":")[0], text)
        self.assertEqual(self.copy.read_bytes(), before)
        self.assertTrue(cache.exists())
        return text

    def test_a_failed_healing_collects_nothing_over_the_copy(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        for how in self.GONE:
            with self.subTest(how), self.fails(2):
                self.lose(how)
                self.collect()
                self.assertEqual(self.copy.read_bytes(), before)
                self.assertIn("disk is full", self.error())
                self.collect(NOW + HOUR)
                self.assertEqual(self.samples(), 2000)
                self.assertIsNone(self.error())
                self.copy.write_bytes(before)

    def test_the_same_run_heals_again_before_it_collects(self) -> None:
        self.collected()
        for how in self.GONE:
            with self.subTest(how), self.fails():
                self.lose(how)
                self.collect()
                self.assertIsNone(self.error())
                self.assertEqual(self.samples(), 2000)
                self.assertEqual(self.samples(self.copy), 2000)

    def test_a_healing_that_only_fails_to_note_itself_does_not_stop_the_collection(self) -> None:
        self.collected()
        self.lose("missing")
        with mock.patch.object(historycopy, "write_json_atomic", side_effect=OSError("disk full")), \
             contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.harvest(NOW + HOUR), "ok")
        self.assertIn("could not restore the history: disk full", err.getvalue())
        self.assertEqual(self.samples(), 2000)

    def test_a_locked_history_is_waited_for_as_long_as_it_takes_to_write(self) -> None:
        self.collected()
        with closing(sqlite3.connect(str(self.db), isolation_level=None, check_same_thread=False)) as holder:
            holder.execute("BEGIN EXCLUSIVE")
            release = threading.Timer(0.6, holder.execute, ("ROLLBACK",))
            release.start()
            try:
                with mock.patch.object(store, "READ_WAIT_SECONDS", 0.05):
                    self.assertEqual(self.harvest(NOW + HOUR), "ok")
            finally:
                release.join()

    def test_bootstrap_after_a_failed_healing_fails_and_keeps_the_copy(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        for how in self.GONE:
            with self.subTest(how), self.fails():
                self.lose(how)
                self.assertEqual(self.bootstrap(), "failed")
                self.assertEqual(self.copy.read_bytes(), before)
                self.bootstrap(NOW + HOUR)
                self.assertEqual(self.samples(), 2000)
                self.copy.write_bytes(before)

    def test_a_lock_during_the_healing_leaves_the_copy(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        self.lose("empty")
        with closing(sqlite3.connect(str(self.db), isolation_level=None)) as holder:
            def locked(real):
                """Held during both attempts to heal, free for everything else the run reads."""
                def call(now: float) -> None:
                    holder.execute("BEGIN EXCLUSIVE")
                    try:
                        real(now)
                    finally:
                        holder.execute("ROLLBACK")
                return call

            with mock.patch.object(historycopy, "WAIT_SECONDS", 0.1), \
                 mock.patch.object(store, "READ_WAIT_SECONDS", 0.1), \
                 mock.patch.object(historycopy, "heal", locked(historycopy.heal)), \
                 mock.patch.object(historycopy, "restore", locked(historycopy.restore)):
                self.collect()
        self.assertEqual(self.copy.read_bytes(), before)
        self.assertIsNotNone(self.error())
        self.collect(NOW + HOUR)
        self.assertEqual(self.samples(), 2000)

    def test_forgetting_after_a_failed_healing_deletes_nothing(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        for how in self.GONE:
            with self.subTest(how), self.fails():
                self.lose(how)
                self.assertIn("disk is full", self.assert_refused(before))

    def test_forgetting_leaves_a_damaged_history_that_could_not_be_healed(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        damage_file(self.db, "garbage")
        broken = self.db.read_bytes()
        with mock.patch.object(historycopy.shutil, "copyfileobj", side_effect=OSError("disk full")):
            self.assert_refused(before)
        self.assertEqual(self.db.read_bytes(), broken)

    def test_forgetting_keeps_the_copy_of_a_history_lost_meanwhile(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        real = usagehours.forget_names
        for how in (*self.GONE, "damaged"):
            def forget_then_lose(how: str = how) -> str:
                outcome = real()
                if how == "damaged":
                    damage_file(self.db, "garbage")
                else:
                    self.lose(how)
                return outcome

            with self.subTest(how), mock.patch.object(usagehours, "forget_names", forget_then_lose):
                self.assert_refused(before)
                # The cache is derived from the logs and holds names; its reports go with the names of the history.
                self.assertNotIn("current", read_json(paths.costs_cache_file()))
            self.heal()

    def test_a_locked_history_is_named_as_the_cause(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        with closing(sqlite3.connect(str(self.db), isolation_level=None)) as holder, \
             mock.patch.object(historycopy, "WAIT_SECONDS", 0.1), mock.patch.object(store, "READ_WAIT_SECONDS", 0.1):
            holder.execute("BEGIN EXCLUSIVE")
            with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                historycopy.restore(NOW)
        self.assertEqual(self.copy.read_bytes(), before)

    def test_without_a_usable_copy_a_new_history_collects(self) -> None:
        self.collected()
        for name in ("missing", "damaged"):
            with self.subTest(name):
                self.lose("uncollected")
                if name == "missing":
                    self.copy.unlink()
                else:
                    self.copy.write_bytes(b"not a database " * 100)
                with closing(sqlite3.connect(str(self.db))) as conn, conn:
                    conn.execute("INSERT INTO samples (observed_at, window, used_pct, resets_at, source) "
                                 "VALUES (1, 'seven_day', 1, 2, 'statusline')")
                self.collect()
                self.assertIsNone(self.error())
                self.assertEqual(self.samples(), 1)
                self.assertEqual(self.samples(self.copy), 1)

    def test_a_copy_that_cannot_be_read_is_not_replaced(self) -> None:
        self.collected()
        for how in ("missing", "empty"):
            with self.subTest(how):
                before = self.copy.read_bytes()
                self.lose(how)
                self.copy.chmod(0)
                try:
                    self.collect()
                finally:
                    self.copy.chmod(0o600)
                self.assertEqual(self.copy.read_bytes(), before)
                self.collect(NOW + HOUR)
                self.assertEqual(self.samples(), 2000)

    def test_forgetting_does_not_rebuild_a_history_that_lost_values(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        with closing(sqlite3.connect(str(self.db))) as conn:
            page = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'samples'").fetchone()[0]
        # An empty page where the measured values start: every statement runs, a rebuild would drop the values.
        raw = bytearray(self.db.read_bytes())
        raw[(page - 1) * 4096:(page - 1) * 4096 + 8] = b"\x0d\x00\x00\x00\x00\x00\x00\x00"
        self.db.write_bytes(bytes(raw))
        self.assertTrue(is_damaged(self.db))
        with mock.patch.object(historycopy.shutil, "copyfileobj", side_effect=OSError("disk full")):
            self.assert_refused(before)
        self.assertEqual(self.db.read_bytes(), bytes(raw))

    def test_an_unreadable_copy_is_not_written_over(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        self.lose("uncollected")
        self.copy.chmod(0)
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                historycopy.refresh()
        finally:
            self.copy.chmod(0o600)
        self.assertEqual(self.copy.read_bytes(), before)

    def test_an_uncollected_history_does_not_replace_the_copy(self) -> None:
        self.collected()
        before = self.copy.read_bytes()
        for how in ("empty", "uncollected"):
            with self.subTest(how):
                self.lose(how)
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    historycopy.refresh()
                self.assertIn("could not copy the history", err.getvalue())
                self.assertEqual(self.copy.read_bytes(), before)
                self.assertNotIn("history-copy.sqlite3.new", self.data_files())


class RestartWithoutCopyTests(CopyTestCase):
    """After a restart without a copy the file set aside is the only source of the earlier percentages."""

    def broken(self) -> bytes:
        self.collected(copy=False)
        damage_file(self.db, "garbage")
        return self.db.read_bytes()

    def test_forgetting_keeps_the_only_source_of_the_earlier_percentages(self) -> None:
        for when in ("healed before", "healed by this call"):
            with self.subTest(when):
                for path in (self.db, self.copy, self.aside, paths.collector_state_file()):
                    path.unlink(missing_ok=True)
                broken = self.broken()
                if when == "healed before":
                    self.heal()
                journal = self.aside.with_name(self.aside.name + "-journal")
                if when == "healed before":  # setting a file aside removes the journal of an earlier one
                    journal.write_bytes(b"of the damage")
                cache = paths.costs_cache_file()
                cache.write_text('{"current": "geheimzweig"}')
                code, text = self.forget()
                self.assertEqual(code, 1)
                self.assertIn("history-damaged.sqlite3 .recover", text)
                self.assertEqual(self.aside.read_bytes(), broken)
                self.assertEqual(journal.exists(), when == "healed before")
                self.assertNotIn("geheimzweig", cache.read_text() if cache.exists() else "")
                self.assertNotIn(b"geheimzweig", self.db.read_bytes())
                self.assertIs(usagehours.names_stored(), True)

                self.aside.unlink()
                self.assertEqual(self.forget()[0], 0)
                self.assertFalse(journal.exists())
                self.assertIs(usagehours.names_stored(), False)

    def test_forgetting_deletes_the_file_after_a_restore_from_the_copy(self) -> None:
        self.collected()
        damage_file(self.db, "garbage")
        self.heal()
        self.assertTrue(self.aside.exists())
        self.assertEqual(self.forget()[0], 0)
        self.assertFalse(self.aside.exists())


class DamagedCopyTests(CopyTestCase):
    """A damaged copy beside a history that is gone is all that is left of the earlier percentages."""

    def lose(self, how: str) -> None:
        self.aside.unlink(missing_ok=True)
        paths.collector_state_file().unlink(missing_ok=True)
        self.db.unlink(missing_ok=True)
        if how == "empty":
            self.db.write_bytes(b"")
        elif how == "uncollected":
            Store(self.db).connect().close()

    def damaged_copy(self) -> bytes:
        self.copy.write_bytes(b"not a database " * 100)
        return self.copy.read_bytes()

    def test_it_is_set_aside_and_the_restart_is_noted(self) -> None:
        self.collected()
        for how in PendingHealTests.GONE:
            with self.subTest(how):
                self.lose(how)
                broken = self.damaged_copy()
                self.heal()
                self.assertEqual(self.aside.read_bytes(), broken)
                self.assertFalse(self.copy.exists())
                self.assertEqual(self.note(), {"at": int(NOW), "from_copy": False})

    def test_the_next_collection_does_not_write_over_it(self) -> None:
        self.collected()
        self.lose("missing")
        broken = self.damaged_copy()
        with contextlib.redirect_stderr(io.StringIO()):
            app.bootstrap(force=True, now=NOW)
        self.assertEqual(self.aside.read_bytes(), broken)

    def test_what_is_set_aside_already_stays(self) -> None:
        self.collected()
        self.lose("missing")
        self.damaged_copy()
        self.aside.write_bytes(b"older")
        self.heal()
        self.assertEqual(self.aside.read_bytes(), b"older")
        self.assertEqual(self.note(), {"at": int(NOW), "from_copy": False})

    def test_a_new_data_folder_and_an_unreadable_copy_say_nothing(self) -> None:
        self.heal()
        self.assertIsNone(self.note())
        self.collected()
        self.lose("missing")
        before = self.copy.read_bytes()
        self.copy.chmod(0)
        try:
            self.heal()
        finally:
            self.copy.chmod(0o600)
        self.assertEqual(self.copy.read_bytes(), before)
        self.assertFalse(self.aside.exists())
        self.assertIsNone(self.note())


if __name__ == "__main__":
    unittest.main()
