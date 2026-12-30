"""A copy of ``history.sqlite3``, made after a collection, and the way back to it when the history breaks.

The measured percentages stand nowhere else.

A file descriptor of the history is only opened while this process has no connection to it: closing any
descriptor of a file drops all POSIX locks of the process on it, those of SQLite included.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Dict, Optional, Tuple

from . import locking, paths, store
from .jsonio import read_json, safe_text, write_json_atomic
from .store import Store, has_table, is_damaged, keep_private, open_read_only

WAIT_SECONDS = 5  # for a lock of another process
NOTE = "history_restored"  # in ``collector.json``
_BUSY, _LOCKED = 5, 6  # SQLite result codes; the module names them only from Python 3.11 on


class CopyKept(OSError):
    """Forgetting stopped with the copy as it was: it holds what the history lost."""


def refresh() -> None:
    """Copy the history; never raises, and the copy of before stays if this one fails."""
    try:
        with locking.exclusive(paths.usage_lock_file()) as held:
            if held:
                write_copy()
    except Exception as exc:  # noqa: BLE001 - the collection itself went well
        print(f"tokentempo: could not copy the history: {safe_text(exc)}", file=sys.stderr)


def write_copy() -> None:
    """Replace the copy by the history as it is now, once the new one passed the check; raises."""
    target = paths.history_copy_file()
    new = _beside(target, ".new")
    try:
        _create_private(new)
        _backup(paths.database_file().resolve(), new)
        with closing(sqlite3.connect(str(new))) as conn:
            if conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("the new copy is damaged")
        # Checked on what would take its place: the history can vanish after its collection, and the statusline
        # starts an empty one.
        if _behind_the_copy(new):
            raise sqlite3.OperationalError("the history holds no finished collection, the copy of before stays")
        os.replace(new, target)
    finally:
        _remove(new)


def heal(now: float) -> None:
    """Bring back a history that is damaged, gone or empty; never raises.

    A locked history and one without permission are left alone.
    """
    try:
        with locking.exclusive(paths.usage_lock_file()) as held:
            if held:
                _heal(now)
    except Exception as exc:  # noqa: BLE001 - neither the poll nor the collection may depend on this
        print(f"tokentempo: could not restore the history: {safe_text(exc)}", file=sys.stderr)


def restore(now: float) -> None:
    """`heal` for a caller that holds the usage lock and is about to write: raises while a healing is still due.

    What it would write otherwise could later replace the copy, or make a damaged file whole without its values.
    """
    failure = None
    try:
        _heal(now)
    except Exception as exc:  # noqa: BLE001 - what counts is the state it leaves
        failure = exc
    history, cause, behind = paths.database_file(), None, True
    if not is_damaged(history):
        # A history that is only locked must not fail here earlier than the write that follows would.
        try:
            behind = not _collected(history, WAIT_SECONDS) and usable_copy() is not False
        except (sqlite3.Error, OSError) as exc:  # why it cannot be told is what stops the write
            behind, cause = usable_copy() is not False, exc
    if behind:
        raise failure or cause or sqlite3.OperationalError("the history is not restored from its copy yet, nothing "
                                                           "was changed; the next run tries again")
    if failure is not None:
        print(f"tokentempo: could not restore the history: {safe_text(failure)}", file=sys.stderr)


def keep_note(state: Dict[str, object]) -> None:
    """Carry the note of a healing into a state read before it, which is about to be written."""
    saved = read_json(paths.collector_state_file(), default={})
    if isinstance(saved, dict) and NOTE in saved:
        state[NOTE] = saved[NOTE]


def usable_copy() -> Optional[bool]:
    """Whether a healing could restore from the copy: collected and not damaged; None if that cannot be told now.

    Whoever would write over it must treat None like True.
    """
    copy = paths.history_copy_file()
    return False if is_damaged(copy) else has_collected(copy)


def name_files() -> Tuple[Tuple[Path, ...], Tuple[Path, ...]]:
    """The files beside the history that may hold names: those to look into, and the damaged ones."""
    history = paths.database_file().resolve()
    copy, aside = paths.history_copy_file(), paths.history_damaged_file()
    return (copy, _beside(copy, ".new"), _beside(history, ".new")), (aside, _beside(aside, ".new"))


def forget(has_history: bool) -> bool:
    """Remove every file that may still hold forgotten names and copy the history anew.

    Returns True if the file set aside stays: after a restart without a copy nothing else holds the earlier values.

    The caller holds the usage lock. Raises if the copy cannot be written again; the old one is gone then.
    Raises `CopyKept` instead if the history was lost or damaged meanwhile: the old copy is all there is.
    """
    history, copy = paths.database_file().resolve(), paths.history_copy_file()
    readable, damaged = name_files()
    kept = paths.history_damaged_file() if _is_only_source() else None
    for leftover in (*readable, *damaged, _beside(history, ".empty")):
        if leftover not in (copy, kept):
            _remove(leftover)
    try:
        if has_history:
            write_copy()
        else:
            _remove(copy)
    except BaseException as exc:
        if (is_damaged(history) or has_collected(history) is False) and usable_copy() is not False:
            raise CopyKept(str(exc)) from exc
        _remove(copy)
        raise
    return kept is not None


def has_collected(path: Path, wait: Optional[float] = None) -> Optional[bool]:
    """Whether the history holds a finished collection; None if that cannot be told right now."""
    try:
        return _collected(path, wait)
    except (sqlite3.Error, OSError):
        return None


def _collected(path: Path, wait: Optional[float]) -> bool:
    """`has_collected` with the reason why it cannot be told."""
    if not path.exists() or path.stat().st_size == 0:
        return False
    with closing(open_read_only(path, wait)) as conn:
        if not has_table(conn, "harvest"):
            return False
        return conn.execute("SELECT 1 FROM harvest WHERE last_success IS NOT NULL").fetchone() is not None


def _behind_the_copy(history: Path) -> bool:
    """Whether `history` holds no finished collection while the copy may: then it must not take its place."""
    return has_collected(history) is not True and usable_copy() is not False


def _heal(now: float) -> None:
    history = paths.database_file().resolve()  # a symlink has to stay one
    copy = paths.history_copy_file()
    damaged = _is_broken(history)
    if damaged:
        _set_aside(history)
    else:
        if has_collected(history) is not False:
            return
        if is_damaged(copy):
            _note(now, from_copy=False)  # first: a file set aside without the note counts as of no use
            _set_copy_aside(copy)
            return
        if not usable_copy():
            return
    from_copy = bool(usable_copy())
    new, empty = _beside(history, ".new"), _beside(history, ".empty")
    try:
        if from_copy:
            source = copy.resolve()
        else:
            source = empty
            _create_private(empty)
            Store(empty).connect().close()
        try:
            keep_private(history)
            _backup(source, history)  # in place, under the locks of SQLite
        except sqlite3.Error:
            # The class of the error does not tell: before Python 3.11 damage raises OperationalError too.
            if not _is_broken(history):
                raise
            # No process can write into a file this broken, so swapping it is safe.
            _create_private(new)
            _backup(source, new)
            journal = _beside(history, "-journal")
            if journal.exists():  # it would be played into the new file
                shutil.move(str(journal), str(_beside(paths.history_damaged_file(), "-journal")))
            os.replace(new, history)
    finally:
        _remove(new)
        _remove(empty)
    _note(now, from_copy)


def _note(now: float, from_copy: bool) -> None:
    state = read_json(paths.collector_state_file(), default={})
    state = state if isinstance(state, dict) else {}
    state[NOTE] = {"at": int(now), "from_copy": from_copy}
    write_json_atomic(paths.collector_state_file(), state)


def _is_only_source() -> bool:
    """Whether the history started anew without a copy and the file of before is still there."""
    state = read_json(paths.collector_state_file(), default={})
    note = state.get(NOTE) if isinstance(state, dict) else None
    return isinstance(note, dict) and note.get("from_copy") is False and paths.history_damaged_file().exists()


def _set_copy_aside(copy: Path) -> None:
    """Move a damaged copy out of the way of the next one, unless a file is set aside already."""
    aside = paths.history_damaged_file()
    if aside.exists():
        return
    _remove_journal(aside)
    journal = _beside(copy, "-journal")
    if journal.exists():
        os.replace(journal, _beside(aside, "-journal"))
    os.replace(copy, aside)


def _is_broken(history: Path) -> bool:
    _roll_back(history)
    return is_damaged(history)


def _roll_back(history: Path) -> None:
    """A journal left behind makes every read-only look fail; a connection that may write deals with it."""
    if not (history.exists() and _beside(history, "-journal").exists()):
        return
    try:
        with closing(sqlite3.connect(str(history), timeout=store.READ_WAIT_SECONDS)) as conn:
            conn.execute("PRAGMA schema_version")
    except sqlite3.Error:
        pass


def _set_aside(history: Path) -> None:
    """Copy, not move: in the gap the statusline would start a new file, with a journal that stays behind."""
    aside = paths.history_damaged_file()
    new = _beside(aside, ".new")
    try:
        _create_private(new)
        with open(history, "rb") as reader, open(new, "wb") as writer:
            shutil.copyfileobj(reader, writer)
        _remove_journal(aside)  # of an earlier damage: SQLite would play it into this file
        os.replace(new, aside)
    finally:
        new.unlink(missing_ok=True)


def _backup(source: Path, target: Path) -> None:
    deadline = time.monotonic() + WAIT_SECONDS

    def give_up(status: int, remaining: int, total: int) -> None:
        # `backup` itself tries a locked file again for ever.
        if status in (_BUSY, _LOCKED) and time.monotonic() > deadline:
            raise sqlite3.OperationalError("database is locked")

    with closing(open_read_only(source, WAIT_SECONDS)) as reader, \
         closing(sqlite3.connect(str(target), timeout=WAIT_SECONDS)) as writer:
        reader.backup(writer, progress=give_up, sleep=0.05)


def _beside(path: Path, suffix: str) -> Path:
    return path.with_name(path.name + suffix)


def _remove_journal(path: Path) -> None:
    _beside(path, "-journal").unlink(missing_ok=True)


def _remove(path: Path) -> None:
    """A database file of our own together with its journal."""
    path.unlink(missing_ok=True)
    _remove_journal(path)


def _create_private(path: Path) -> None:
    """A new empty file, readable by its user only from the start: it will hold names."""
    _remove(path)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
