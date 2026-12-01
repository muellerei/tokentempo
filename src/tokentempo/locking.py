"""Exclusive file lock with a short wait, shared by the budget file and the guard log."""

from __future__ import annotations

import fcntl
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

LOCK_WAIT_SECONDS = 1.0  # a hook or the statusline must not hang on a stuck holder


def _acquire(lock: object) -> bool:
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)


@contextmanager
def exclusive(path: Path) -> Iterator[bool]:
    """Hold the lock file at ``path`` exclusively; yields False if it could not be had within the wait.

    Opening the file can raise OSError (the caller decides what that means).
    """
    with open(path, "a") as lock:
        if not _acquire(lock):
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
