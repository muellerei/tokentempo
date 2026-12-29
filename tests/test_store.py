from __future__ import annotations

import sqlite3
import stat
import time
import unittest
from contextlib import closing
from unittest import mock

from helpers import DAMAGE_KINDS, TempHomeTestCase, damage_history, locked_history
from tokentempo import paths
from tokentempo import store as store_module
from tokentempo.model import Snapshot, Window
from tokentempo.store import Store, has_table, is_damaged, open_read_only


def snap(ts: int, used: float, resets: int = 2_000_000_000) -> Snapshot:
    return Snapshot(observed_at=1_900_000_000 + ts, source="statusline", windows={"seven_day": Window("seven_day", used, resets)})


class StoreTests(TempHomeTestCase):
    def test_writes_only_on_change(self) -> None:
        store = Store(paths.database_file())
        self.assertEqual(store.record(snap(1, 10.0)), 1)
        self.assertEqual(store.record(snap(2, 10.0)), 0)   # unchanged
        self.assertEqual(store.record(snap(3, 10.3)), 0)   # below threshold
        self.assertEqual(store.record(snap(4, 11.0)), 1)
        self.assertEqual(store.record(snap(5, 11.0, resets=2_000_000_030)), 0)  # jitter
        self.assertEqual(store.record(snap(6, 11.0, resets=2_000_604_800)), 1)  # new window
        self.assertEqual(len(store.samples("seven_day")), 3)

    def test_the_database_is_private_new_and_existing(self) -> None:
        store = Store(paths.database_file())
        store.record(snap(1, 10.0))
        self.assertEqual(stat.S_IMODE(paths.database_file().stat().st_mode), 0o600)
        paths.database_file().chmod(0o644)
        store.samples("seven_day")
        self.assertEqual(stat.S_IMODE(paths.database_file().stat().st_mode), 0o600)

    def test_damage_is_told_apart_from_what_only_looks_broken_for_now(self) -> None:
        path = paths.database_file()
        self.assertFalse(is_damaged(path))  # no file
        self.assertFalse(path.exists())
        path.write_bytes(b"")
        self.assertFalse(is_damaged(path))
        Store(path).record(snap(1, 10.0))
        self.assertFalse(is_damaged(path))
        with locked_history(path):
            self.assertFalse(is_damaged(path))
        path.chmod(0)
        try:
            self.assertFalse(is_damaged(path))
        finally:
            path.chmod(0o600)
        for kind in DAMAGE_KINDS:
            with self.subTest(kind):
                damage_history(path, kind)
                self.assertTrue(is_damaged(path))

    def test_a_look_into_the_history_never_writes_and_gives_up_after_the_wait(self) -> None:
        path = paths.database_file()
        with self.assertRaises(sqlite3.OperationalError):
            open_read_only(path)
        self.assertFalse(path.exists())
        Store(path).connect().close()
        with closing(open_read_only(path)) as conn:
            self.assertTrue(has_table(conn, "samples"))
            self.assertFalse(has_table(conn, "idx_samples_window_time"))  # an index, not a table
            self.assertFalse(has_table(conn, "harvest"))
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM samples")
        # Read at the call, so that whoever replaces the constant is heard.
        with locked_history(path), mock.patch.object(store_module, "READ_WAIT_SECONDS", 0.05):
            for timeout in (None, 0.05):
                started = time.monotonic()
                with closing(open_read_only(path, timeout)) as conn, self.assertRaises(sqlite3.OperationalError):
                    has_table(conn, "samples")
                self.assertLess(time.monotonic() - started, 0.8)


if __name__ == "__main__":
    unittest.main()
