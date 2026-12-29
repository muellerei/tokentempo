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

from helpers import DAMAGE_KINDS, damage_file, locked_history
from test_usagehours import H, HOUR, NOW, HarvestTestCase, rec
from tokentempo import historycopy, locking, paths
from tokentempo.jsonio import read_json, write_json_atomic
from tokentempo.store import is_damaged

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
        with closing(sqlite3.connect(str(self.db))) as conn, conn:
            conn.executemany("INSERT INTO samples (observed_at, window, used_pct, resets_at, source) "
                             "VALUES (?, 'seven_day', 1, 2, 'x')", [(i,) for i in range(2000)])
        if copy:
            historycopy.write_copy()

    def heal(self, now: float = NOW) -> str:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            historycopy.heal(now)
        return err.getvalue()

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
        with locked_history(self.db):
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


if __name__ == "__main__":
    unittest.main()
