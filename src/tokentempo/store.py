"""Data-sparing usage history in SQLite.

A row is written only when the usage of a window actually changed or a new
window started. Idle periods therefore produce no rows at all.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path
from typing import List, Optional, Tuple

from .model import Snapshot, Window

# Usage changes smaller than this (percentage points) are ignored.
MIN_CHANGE_PCT = 0.5
# Reset timestamps may jitter by a few seconds between sources.
RESET_TOLERANCE_SECONDS = 15 * 60
# History older than this is pruned.
RETENTION_DAYS = 400
# The interface and `doctor` wait for a look into the history: a longer lock counts as "cannot be told".
READ_WAIT_SECONDS = 1.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id          INTEGER PRIMARY KEY,
    observed_at INTEGER NOT NULL,
    window      TEXT    NOT NULL,
    used_pct    REAL    NOT NULL,
    resets_at   INTEGER NOT NULL,
    source      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_samples_window_time ON samples (window, observed_at);
"""

Sample = Tuple[int, float, int]  # (observed_at, used_pct, resets_at)


def keep_private(path: Path) -> None:
    """The history holds project and branch names: readable by its user only.

    SQLite gives its journal the mode of the database.
    """
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except FileNotFoundError:
        # O_EXCL: closing a descriptor of an existing database would drop the locks of this process on it.
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        return
    if mode != 0o600:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass  # a file of another owner: the hooks still have to work


def open_read_only(path: Path, timeout: Optional[float] = None) -> sqlite3.Connection:
    """A connection that neither writes nor creates the file."""
    wait = READ_WAIT_SECONDS if timeout is None else timeout
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=wait)


def has_table(conn: sqlite3.Connection, name: str) -> bool:
    """The statusline creates the history with its samples only; the other tables come with the first collection."""
    found = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    return found is not None


def is_damaged(path: Path) -> bool:
    """Whether the history is broken itself; locked, no permission or no file is not. Reads only."""
    try:
        if not path.exists():
            return False
        with closing(open_read_only(path)) as conn:
            return conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"
    # The class is all that tells them apart before Python 3.11, and OperationalError is a DatabaseError.
    except (sqlite3.OperationalError, OSError):
        return False
    except sqlite3.DatabaseError:
        return True


class Store:
    def __init__(self, path: Path, wait: float = 5) -> None:
        self._path = path
        self._wait = wait  # seconds to wait for a lock of another process

    def connect(self) -> sqlite3.Connection:
        keep_private(self._path)
        conn = sqlite3.connect(str(self._path), timeout=self._wait)
        conn.executescript(SCHEMA)
        return conn

    def last_sample(self, window: str) -> Optional[Sample]:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT observed_at, used_pct, resets_at FROM samples "
                "WHERE window = ? ORDER BY observed_at DESC, id DESC LIMIT 1",
                (window,),
            ).fetchone()
        return (int(row[0]), float(row[1]), int(row[2])) if row else None

    @staticmethod
    def _is_change(previous: Optional[Sample], window: Window) -> bool:
        if previous is None:
            return True
        _, used, resets_at = previous
        if abs(resets_at - window.resets_at) > RESET_TOLERANCE_SECONDS:
            return True  # a new window started
        return abs(used - window.used_pct) >= MIN_CHANGE_PCT

    def record(self, snapshot: Snapshot) -> int:
        """Store all changed windows of a snapshot; return the number of rows written."""
        written = 0
        with closing(self.connect()) as conn, conn:
            for window in snapshot.windows.values():
                row = conn.execute(
                    "SELECT observed_at, used_pct, resets_at FROM samples "
                    "WHERE window = ? ORDER BY observed_at DESC, id DESC LIMIT 1",
                    (window.name,),
                ).fetchone()
                previous = (int(row[0]), float(row[1]), int(row[2])) if row else None
                if not self._is_change(previous, window):
                    continue
                conn.execute(
                    "INSERT INTO samples (observed_at, window, used_pct, resets_at, source) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (snapshot.observed_at, window.name, window.used_pct, window.resets_at, snapshot.source),
                )
                written += 1
            if written:
                cutoff = int(time.time()) - RETENTION_DAYS * 86400
                conn.execute("DELETE FROM samples WHERE observed_at < ?", (cutoff,))
        return written

    def samples(self, window: str, since: int = 0) -> List[Sample]:
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT observed_at, used_pct, resets_at FROM samples "
                "WHERE window = ? AND observed_at >= ? ORDER BY observed_at, id",
                (window, since),
            ).fetchall()
        return [(int(r[0]), float(r[1]), int(r[2])) for r in rows]
