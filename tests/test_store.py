from __future__ import annotations

import unittest

from helpers import TempHomeTestCase
from tokentempo import paths
from tokentempo.model import Snapshot, Window
from tokentempo.store import Store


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


if __name__ == "__main__":
    unittest.main()
