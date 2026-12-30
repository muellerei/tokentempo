"""The user's own periods in ``metering.json``: the one place that reads, checks and writes them.

An entry with an end counts in its hours instead of the announced list. One without an end is a lasting change
(limit, plan) and counts on top. An entry with ``ignore`` only switches the report of detected periods off.
Anyone may have edited the file: it is checked like a new entry, and if anything is wrong no entry counts.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import List, NamedTuple, Optional, Sequence, Tuple

from . import locking, metering, paths
from .jsonio import write_json_atomic

VERSION = 1
SIZE_LIMIT = 64 * 1024  # far more than anybody types; the statusline reads the file at every call
FACTOR_RANGE = (0.05, 20.0)
# 2000 to 2100: any time outside is a mistake, and every one inside can be shown and counted in hours.
TIME_RANGE = (946_684_800, 4_102_444_800)


class Entry(NamedTuple):
    start: int               # epoch seconds, a full hour
    end: Optional[int]       # None: a lasting change
    factor: Optional[float]  # None for an entry that only ignores
    ignore: bool = False


class Refused(ValueError):
    """Why an entry was not added or removed: a key below ``metering.refused.`` of the texts."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def own_periods(entries: Sequence[Entry]) -> List[metering.Period]:
    """The entries with an end and a factor: they count in their hours instead of the announced list."""
    return [metering.Period(e.start, e.end, e.factor) for e in entries if e.end is not None and e.factor is not None]


def lasting(entries: Sequence[Entry]) -> List[Tuple[int, float]]:
    """The lasting changes as (start, factor)."""
    return [(e.start, e.factor) for e in entries if e.end is None and e.factor is not None]


def muted(entries: Sequence[Entry]) -> List[Tuple[int, int]]:
    """The spans for which the report of detected periods is switched off."""
    return [(e.start, e.end) for e in entries if e.ignore and e.end is not None]


def _number(value: object, low: float, high: float) -> bool:
    # Comparisons only: false for NaN, and an integer too large for a float raises nothing.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def _problem(entry: Entry) -> Optional[str]:
    times = (entry.start,) if entry.end is None else (entry.start, entry.end)
    if not all(_number(t, *TIME_RANGE) and t % 3600 == 0 for t in times):
        return "time"
    if entry.end is not None and entry.end <= entry.start:
        return "order"
    if entry.ignore:
        return "ignore_open" if entry.end is None else "ignore_factor" if entry.factor is not None else None
    return None if _number(entry.factor, *FACTOR_RANGE) else "factor"


def _problem_together(entries: List[Entry]) -> Optional[str]:
    """For entries in the order of their start."""
    if len({e.start for e in entries}) < len(entries):
        return "same_start"
    reached, lasting = 0, 1.0
    low, high = FACTOR_RANGE
    for entry in entries:
        if entry.end is not None:
            if entry.start < reached:
                return "overlap"
            reached = entry.end
        else:
            lasting *= entry.factor  # type: ignore[operator]
            # Lasting changes multiply; unbounded, they would take the forecast to 0 or to infinity.
            if not low * .999999 <= lasting <= high * 1.000001:
                return "together"
    return None


def _entry(saved: object) -> Optional[Entry]:
    """One stored entry, None if it has another shape; the values are checked by the caller."""
    if not isinstance(saved, dict):
        return None
    ignore = saved.get("ignore", False)
    if not isinstance(ignore, bool) or set(saved) - {"ignore"} != {"start", "end"} | (set() if ignore else {"factor"}):
        return None
    return Entry(saved["start"], saved["end"], saved.get("factor"), ignore)


def load() -> Optional[List[Entry]]:
    """The entries by their start; empty without a file, None if the file cannot be read or is not valid."""
    try:
        # Not blocking: a pipe in its place must not hang the statusline.
        with os.fdopen(os.open(paths.metering_file(), os.O_RDONLY | os.O_NONBLOCK), "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None
            content = handle.read(SIZE_LIMIT + 1)
    except FileNotFoundError:
        return []
    except OSError:
        return None
    try:
        saved = json.loads(content.decode("utf-8")) if len(content) <= SIZE_LIMIT else None
    except (ValueError, RecursionError):
        return None
    if not (isinstance(saved, dict) and type(saved.get("version")) is int and saved["version"] == VERSION
            and isinstance(saved.get("periods"), list)):
        return None
    entries = [_entry(item) for item in saved["periods"]]
    if any(entry is None or _problem(entry) for entry in entries):
        return None
    ordered = sorted((Entry(int(e.start), None if e.end is None else int(e.end),  # type: ignore[union-attr]
                            None if e.ignore else float(e.factor), e.ignore)      # type: ignore[union-attr, arg-type]
                      for e in entries), key=lambda e: e.start)
    return None if _problem_together(ordered) else ordered


def _change(change) -> Entry:
    """Read, change and write under one lock, so that two calls at once lose nothing.

    `change(entries)` returns (the new list, the entry it is about) and raises `Refused`.
    """
    with locking.exclusive(paths.metering_lock_file()) as held:
        if not held:
            raise Refused("busy")
        entries = load()
        if entries is None:
            raise Refused("damaged")
        entries, result = change(entries)
        entries = sorted(entries, key=lambda e: e.start)
        reason = _problem_together(entries)
        if reason:
            raise Refused(reason)
        write_json_atomic(paths.metering_file(), {"version": VERSION, "periods": [
            {"start": e.start, "end": e.end, **({"ignore": True} if e.ignore else {"factor": e.factor})}
            for e in entries]})
        return result


def add(entry: Entry) -> Entry:
    reason = _problem(entry)
    if reason:
        raise Refused(reason)
    return _change(lambda entries: (entries + [entry], entry))


def remove(start: int) -> Entry:
    def change(entries: List[Entry]):
        found = [e for e in entries if e.start == start]
        if not found:
            raise Refused("not_found")
        return [e for e in entries if e.start != start], found[0]

    return _change(change)
