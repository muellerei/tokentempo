"""Finds periods in which a percent of the week limit brought more or fewer tokens than otherwise.

Pure functions on hours since the epoch: nothing here reads a file or a database. A finding says what was
measured, never why.
"""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from . import metering
from .costs import model_family
from .forecast import Sample, finished_groups, measured_weeks
from .forecasts import HISTORY_DAYS
from .metering import WEEK_HOURS

HOUR = 3600
WINDOW_HOURS = HISTORY_DAYS * 24  # as far back as the forecast looks

# Opus brought 5.3 million weighted tokens per point, Sonnet with Haiku 9.4 (one user, 26 days). Between 1.4
# and 2.2 the search gives the same result; Fable is not measured.
MODEL_WEIGHT = {"opus": 1.6, "fable": 1.6}

MIN_HOURS = 24          # a period is at least this long ...
MIN_POINTS = 4          # ... and holds this many points
REST_HOURS = 120        # as long as this must lie outside it ...
REST_POINTS = 10        # ... with this many points
BEFORE_HOURS = 120      # without normal time ahead of it, the time before a rise would look like a fall
AFTER_HOURS = 48        # a shorter time after a period is not compared on its own
STEP = 12               # hours between the starts and ends tried first
NEAR = .8               # of what the best split in either direction explains
CHEAPER = 1 / 1.5       # factor below which a percent brought clearly more
MAX_FINDINGS = 3
RUNNING_HOURS = 24      # a period that reaches this close to the newest usage has not ended
SETTLED_HOURS = 168     # after this long a finished period no longer changes
SAME_HOURS = 24         # a new result this close to a held one is the same period ...
SAME_FACTOR = .05
FACTOR_RANGE = (0.05, 20.0)

Hours = List[Optional[float]]


class Finding(NamedTuple):
    start: int     # epoch hour
    end: int       # epoch hour, exclusive
    factor: float  # below 1: a percent brought more tokens than otherwise


def _span(start: float, end: float) -> range:
    return range(int(start // HOUR), -int(-end // HOUR))


def measured_hours(samples: Sequence[Sample], five_hour: Sequence[Sample],
                   tokens: Iterable[Tuple[int, Optional[str], float]], complete_from: int, now: float,
                   excluded: Sequence[Tuple[int, int]] = (), lasting: Sequence[Tuple[int, float]] = ()
                   ) -> Tuple[int, Hours, Hours]:
    """(first hour, percent gained, tokens) for every hour up to now; None where an hour says nothing.

    `tokens` holds (epoch hour, model, weighted tokens). `excluded` are periods in epoch seconds to leave
    out, `lasting` are (start, factor) of changes that hold from then on and are taken out of the percent.
    """
    now_hour = int(now) // HOUR
    gains: Dict[int, float] = {}
    # As if a week had passed, so that the running window is among them.
    later = now + WEEK_HOURS * HOUR
    for group, week in zip(finished_groups(samples, later), measured_weeks(samples, later)):
        begin = metering.first_hour(week.resets_at) - WEEK_HOURS
        for hour in range(begin, begin + WEEK_HOURS):
            gains.pop(hour, None)  # after an early reset the later window says what was used
        # The first measurement holds all that was used before it, at hours nobody knows.
        first = max(0, math.ceil((min(group)[0] - (week.resets_at - WEEK_HOURS * HOUR)) / HOUR))
        for h in range(first, week.last_idx):
            gain = week.hourly[h + 1] - week.hourly[h]
            if gain >= 0:
                gains[begin + h] = gain
    blocked: Set[int] = set()
    for observed, used, resets_at in five_hour:
        if used >= 100:  # further work ran on credits, which costs no percent
            blocked.update(_span(observed, resets_at))
    for start, end in excluded:
        blocked.update(_span(start, end))
    lower = max(complete_from // HOUR, now_hour - WINDOW_HOURS)
    kept = {h: g for h, g in gains.items() if lower <= h < now_hour and h not in blocked}
    if not kept:
        return now_hour, [], []
    used_tokens: Dict[int, float] = {}
    for hour, model, amount in tokens:
        if hour in kept:
            used_tokens[hour] = used_tokens.get(hour, 0.0) + amount * MODEL_WEIGHT.get(model_family(model), 1.0)
    percent: Hours = []
    spent: Hours = []
    first = min(kept)
    for hour in range(first, now_hour):
        gain = kept.get(hour)
        if gain is not None:
            for start, factor in lasting:
                if hour * HOUR >= start:
                    gain /= factor
        percent.append(gain)
        spent.append(None if gain is None else used_tokens.get(hour, 0.0))
    return first, percent, spent


def _best(percent: List[float], tokens: List[float], dearer: bool) -> Optional[Tuple[int, int, float]]:
    """The span that splits the hours best into inside and outside, from the two running totals."""
    n = len(percent) - 1
    all_percent, all_tokens = percent[n], tokens[n]
    if all_tokens <= 0:
        return None
    whole = all_percent ** 2 / all_tokens
    either = 0.0  # best of both directions
    best, factor, start, end = 0.0, 1.0, 0, 0

    def look(starts: range, ends: range) -> None:
        nonlocal either, best, factor, start, end
        step = ends.step
        for a in starts:
            low = ends.start
            if low < a + MIN_HOURS:
                low += -(-(a + MIN_HOURS - low) // step) * step
            high = min(ends.stop, a + n - REST_HOURS + 1)
            if low >= high:
                continue
            percent_a, tokens_a, late = percent[a], tokens[a], a >= BEFORE_HOURS
            for b, percent_b, tokens_b in zip(range(low, high, step), percent[low:high:step],
                                              tokens[low:high:step]):
                inside = percent_b - percent_a
                if inside < MIN_POINTS:
                    continue
                outside = all_percent - inside
                if outside < REST_POINTS:
                    continue
                spent = tokens_b - tokens_a
                rest = all_tokens - spent
                if spent <= 0 or rest <= 0:
                    continue
                score = inside * inside / spent + outside * outside / rest - whole
                if score > either:
                    either = score
                if late and score > best and (inside * rest > outside * spent) == dearer \
                        and inside * rest != outside * spent:
                    best, factor, start, end = score, (inside / spent) / (outside / rest), a, b

    grid = range(n % STEP, n + 1, STEP)  # ends with the newest hour
    look(grid, grid)
    if end == 0:
        return None
    look(range(max(0, start - STEP), start + STEP + 1), range(end - STEP, min(n, end + STEP) + 1))
    limit = 1 / CHEAPER
    if best < NEAR * either or not (factor > limit if dearer else factor < CHEAPER):
        return None
    inside, spent = percent[end] - percent[start], tokens[end] - tokens[start]
    # The same distance against the time before alone and, if long enough, against the time after alone.
    for i, j, least in ((0, start, 0), (end, n, AFTER_HOURS)):
        if j - i < least or j <= i:
            continue
        outside, rest = percent[j] - percent[i], tokens[j] - tokens[i]
        if rest <= 0 or outside < MIN_POINTS:
            if least == 0:
                return None
            continue
        if not (inside * rest * CHEAPER > outside * spent if dearer else inside * rest < CHEAPER * outside * spent):
            return None
    return start, end, factor


def _totals(values: Sequence[Optional[float]]) -> List[float]:
    totals = [0.0]
    for value in values:
        totals.append(totals[-1] + (value or 0))
    return totals


def search_all(gains: Hours, tokens: Hours) -> List[Tuple[int, int, float]]:
    """Up to three periods as (start, end, factor), indices into the hours; each is taken out before the next."""
    gains, tokens = list(gains), list(tokens)
    found: List[Tuple[int, int, float]] = []
    for _ in range(MAX_FINDINGS):
        percent, spent = _totals(gains), _totals(tokens)
        # Cheaper first: "dearer since" and "cheaper before" are the same border.
        result = _best(percent, spent, False) or _best(percent, spent, True)
        if result is None or any(result[0] < b and a < result[1] for a, b, _ in found):
            break
        found.append(result)
        for h in range(result[0], result[1]):
            gains[h] = tokens[h] = None
    return found


def _overlap(a: Finding, b: Finding) -> bool:
    return a.start < b.end and b.start < a.end


def _same(a: Finding, b: Finding) -> bool:
    return (abs(a.start - b.start) <= SAME_HOURS and abs(a.end - b.end) <= SAME_HOURS
            and abs(a.factor - b.factor) <= SAME_FACTOR)


def update(first: int, gains: Hours, tokens: Hours, now_hour: int, held: Sequence[Finding]
           ) -> Tuple[List[Tuple[Finding, bool]], List[Finding]]:
    """(what holds now as (finding, running), the findings to hold on to) from the hours and those held so far.

    A finished period in which a percent brought more is held until its end is older than the window:
    it would otherwise vanish while the weeks it repriced still count. For seven days a clearly different
    result replaces it, and a running one lifts it (it had not ended); after that its hours leave the search.
    """
    held = [k for k in held if k.end >= now_hour - WINDOW_HOURS]
    settled = [k for k in held if now_hour - k.end >= SETTLED_HOURS]
    loose = [k for k in held if now_hour - k.end < SETTLED_HOURS]
    newest = first + max((i + 1 for i, t in enumerate(tokens) if t), default=0)
    open_gains, open_tokens = list(gains), list(tokens)
    for k in settled:
        for h in range(max(0, k.start - first), min(len(open_gains), k.end - first)):
            open_gains[h] = open_tokens[h] = None
    found = [Finding(first + a, first + b, f) for a, b, f in search_all(open_gains, open_tokens)]
    found = [q for q in found if not any(_overlap(q, k) for k in settled)]
    running = [q for q in found if q.end >= newest - RUNNING_HOURS]
    for q in found:
        if q.factor >= 1:
            continue
        over = [k for k in loose if _overlap(q, k)]
        if q in running:
            loose = [k for k in loose if k not in over]
        elif not (len(over) == 1 and _same(over[0], q)):
            loose = [k for k in loose if k not in over] + [q]
    held = sorted(settled + loose)
    listed = [(k, False) for k in held] + [(q, True) for q in running]
    listed += [(q, False) for q in found if q.factor > 1 and q not in running]
    return sorted(listed), held


def as_detected(listed: Sequence[Tuple[Finding, bool]]) -> List[Dict[str, object]]:
    return [{"start": f.start * HOUR, "end": f.end * HOUR, "factor": round(f.factor, 4), "running": running}
            for f, running in listed]


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def read_detected(saved: object) -> List[Dict[str, object]]:
    """The valid entries of `detected` in the loaded ``session_history.json``; anyone may have edited it."""
    entries = saved.get("detected") if isinstance(saved, dict) else None
    if not isinstance(entries, list):
        return []
    low, high = FACTOR_RANGE
    return [e for e in entries
            if isinstance(e, dict) and all(_number(e.get(k)) for k in ("start", "end", "factor"))
            and isinstance(e.get("running"), bool) and e["start"] < e["end"] and low <= e["factor"] <= high]
