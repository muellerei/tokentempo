"""Finds periods in which a percent of the week limit brought more or fewer tokens than otherwise, and says
how many tokens a percent brought.

Pure functions on hours since the epoch: nothing here reads a file or a database. A finding says what was
measured, never why.
"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_right
from typing import Dict, Iterable, Iterator, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from . import metering
from .costs import model_family
from .forecast import HISTORY_DAYS, Sample, WeekHistory, finished_groups, measured_weeks
from .metering import WEEK_HOURS
from .store import RESET_TOLERANCE_SECONDS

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
PERMANENT_HOURS = 28 * 24   # a change that has run longer is the usual measure now (set, not measured)

NOW_POINTS = 10         # fewer points in whole percent say too little about a week ...
PART_POINTS = 4         # ... except within a detected period, which was found on this many
VALUE_WEEKS = 8
COURSE_HOURS = 48       # each value of the course looks this far back ...
COURSE_STEP = 3         # ... every so many hours ...
COURSE_POINTS = 4       # ... and needs this many points
RANGE_VALUES = 20

Hours = List[Optional[float]]
Entry = Dict[str, object]  # one of `detected`


class Finding(NamedTuple):
    start: int     # epoch hour
    end: int       # epoch hour, exclusive
    factor: float  # below 1: a percent brought more tokens than otherwise


def _span(start: float, end: float) -> range:
    return range(int(start // HOUR), -int(-end // HOUR))


def _windows(samples: Sequence[Sample], now: float) -> Iterator[Tuple[List[Sample], WeekHistory, int]]:
    """(samples, week, epoch hour it begins) of every window, the running one too; a later one takes over hours."""
    # As if a week had passed, so that the running window is among them.
    later = now + WEEK_HOURS * HOUR
    for group, week in zip(finished_groups(samples, later), measured_weeks(samples, later)):
        yield group, week, metering.first_hour(week.resets_at) - WEEK_HOURS


def measured_hours(samples: Sequence[Sample], five_hour: Sequence[Sample],
                   tokens: Iterable[Tuple[int, Optional[str], float]], complete_from: int, now: float,
                   excluded: Sequence[Tuple[int, int]] = (), lasting: Sequence[Tuple[int, float]] = (),
                   weights: Mapping[str, float] = MODEL_WEIGHT) -> Tuple[int, Hours, Hours]:
    """(first hour, percent gained, tokens) for every hour up to now; None where an hour says nothing.

    `tokens` holds (epoch hour, model, weighted tokens). `excluded` are periods in epoch seconds to leave
    out, `lasting` are (start, factor) of changes that hold from then on and are taken out of the percent.
    """
    now_hour = int(now) // HOUR
    gains: Dict[int, float] = {}
    for group, week, begin in _windows(samples, now):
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
            used_tokens[hour] = used_tokens.get(hour, 0.0) + amount * weights.get(model_family(model), 1.0)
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


def update(first: int, gains: Hours, tokens: Hours, now_hour: int, held: Sequence[Finding],
           own: Sequence[metering.Period] = (), muted: Sequence[Tuple[int, int]] = (), newest_left_out: int = 0
           ) -> Tuple[List[Tuple[Finding, bool]], List[Finding]]:
    """(what holds now as (finding, running), the findings to hold on to) from the hours and those held so far.

    A finished period in which a percent brought more is held until its end is older than the window:
    it would otherwise vanish while the weeks it repriced still count. For seven days a clearly different
    result replaces it, and a running one lifts it (it had not ended); after that its hours leave the search.

    `own` are the user's periods with a factor: a finished cheaper period next to one is not held, the search
    finds that change again across the hours left out. One that overlaps a span in `muted` (seconds, the report
    is switched off) stays as it is. `newest_left_out` is the hour after the last usage that was left out of
    `tokens`: without it a period before a long entry would seem to be running.
    """
    def mine(f: Finding) -> bool:
        return metering.reaches(f.start * HOUR, f.end * HOUR, own)

    def fixed(k: Finding) -> bool:
        return (now_hour - k.end >= SETTLED_HOURS
                or any(k.start * HOUR < end and start < k.end * HOUR for start, end in muted))

    held = [k for k in held if k.end >= now_hour - WINDOW_HOURS and not mine(k)]
    settled = [k for k in held if fixed(k)]
    loose = [k for k in held if not fixed(k)]
    newest = max(newest_left_out, first + max((i + 1 for i, t in enumerate(tokens) if t), default=0))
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
        elif not (mine(q) or len(over) == 1 and _same(over[0], q)):
            loose = [k for k in loose if k not in over] + [q]
    held = sorted(settled + loose)
    listed = [(k, False) for k in held] + [(q, True) for q in running]
    listed += [(q, False) for q in found if q.factor > 1 and q not in running]
    return sorted(listed), held


def as_detected(listed: Sequence[Tuple[Finding, bool]]) -> List[Dict[str, object]]:
    return [{"start": f.start * HOUR, "end": f.end * HOUR, "factor": round(f.factor, 4), "running": running}
            for f, running in listed]


def _number(value: object) -> bool:
    # Bounds instead of isfinite, which raises on an integer too large for a float.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -1e15 < value < 1e15


def read_detected(saved: object) -> List[Dict[str, object]]:
    """The valid entries of `detected` in the loaded ``session_history.json``; anyone may have edited it."""
    entries = saved.get("detected") if isinstance(saved, dict) else None
    if not isinstance(entries, list):
        return []
    low, high = FACTOR_RANGE
    return [e for e in entries
            if isinstance(e, dict) and all(_number(e.get(k)) for k in ("start", "end", "factor"))
            and isinstance(e.get("running"), bool) and e["start"] < e["end"] and low <= e["factor"] <= high]


def visible(detected: Sequence[Entry], muted: Sequence[Tuple[int, int]]) -> List[Entry]:
    """Those of `detected` that the user has not switched off: `muted` are (start, end) in epoch seconds."""
    return [e for e in detected if not any(e["start"] < end and start < e["end"] for start, end in muted)]


# ---------------------------------------------------------------- what a percent brought

def _permanent(entry: Entry, now: float) -> bool:
    return bool(entry["running"]) and now - entry["start"] > PERMANENT_HOURS * HOUR


def percent_change(detected: Sequence[Entry], week_start: float, now: float) -> Optional[Dict[str, object]]:
    """The running period, else the last finished one that reaches into the week from `week_start` on.

    `ratio` is how much more a percent brought, so it is the inverse of the factor.
    """
    entries = [e for e in detected if not _permanent(e, now)]
    running = [e for e in entries if e["running"]]
    ended = [e for e in entries if not e["running"] and e["end"] > week_start and e["start"] < now]
    if not running and not ended:
        return None
    entry = max(running, key=lambda e: e["start"]) if running else max(ended, key=lambda e: e["end"])
    return {"from": int(entry["start"]), "until": None if running else int(entry["end"]),
            "ratio": round(1 / entry["factor"], 3), "phase": "running" if running else "ended"}


def _per_point(percent: float, tokens: float, least: float) -> Optional[float]:
    """Million tokens per point; None under `least` points (rounded, sums of fractions fall just short)."""
    if round(percent, 6) < least or tokens <= 0:
        return None
    return round(tokens / 1e6 / percent, 3)


def percent_values(samples: Sequence[Sample], five_hour: Sequence[Sample],
                   tokens: Sequence[Tuple[int, Optional[str], float]], complete_from: int,
                   detected: Sequence[Entry], now: float) -> Dict[str, object]:
    """How many million tokens a point brought: now, usually, per week and over time.

    Without the model weight of the search, so that the numbers fit the tokens shown elsewhere. Always sum by
    sum over the hours the search looks at.
    """
    first, percent, spent = measured_hours(samples, five_hour, tokens, complete_from, now, weights={})
    opus = measured_hours(samples, five_hour, [t for t in tokens if model_family(t[1]) == "opus"], complete_from,
                          now, weights={})[2]
    now_hour = int(now) // HOUR
    measured = [first + i for i, gain in enumerate(percent) if gain is not None]
    reset_of: Dict[int, int] = {}
    for _, week, begin in _windows(samples, now):
        for hour in range(begin, begin + WEEK_HOURS):
            reset_of[hour] = week.resets_at
    current = reset_of.get(now_hour)
    if current is not None and current <= now:
        current = None

    permanent = [e for e in detected if _permanent(e, now)]
    since = int(max(e["start"] for e in permanent) // HOUR) if permanent else None
    # An hour belongs to one period: the running one, then a kept cheaper one, then a finished dearer one.
    ranked = sorted((e for e in detected if not _permanent(e, now)),
                    key=lambda e: (0 if e["running"] else 1 if e["factor"] < 1 else 2, e["start"]))
    held: Dict[int, Entry] = {}
    for entry in ranked:
        for hour in range(max(first, int(entry["start"] // HOUR)), min(now_hour, -int(-entry["end"] // HOUR))):
            held.setdefault(hour, entry)

    def sums(hours: Sequence[int]) -> Tuple[float, float]:
        return sum(percent[h - first] for h in hours), sum(spent[h - first] for h in hours)

    by_week: Dict[int, List[int]] = {}
    for hour in measured:
        by_week.setdefault(reset_of[hour], []).append(hour)
    weeks: List[List[Dict[str, object]]] = []
    for reset, hours in sorted(by_week.items()):
        if round(sums(hours)[0], 6) < NOW_POINTS:
            continue
        parts: Dict[Optional[str], List[int]] = {}  # in the order they start
        for hour in hours:
            entry = held.get(hour)
            changed = None if entry is None else "more" if entry["factor"] < 1 else "less"
            parts.setdefault(changed, []).append(hour)
        least = NOW_POINTS if list(parts) == [None] else PART_POINTS
        rows = []
        for changed, part in parts.items():
            points, used = sums(part)
            value = _per_point(points, used, least)
            if value is not None:
                rows.append({"reset": reset, "value": value, "points": round(points, 1),
                             "tokens": round(used / 1e6, 3),
                             "opus_share": round(sum(opus[h - first] for h in part) / used, 3),
                             "changed": changed, "running": reset == current})
        if rows:
            weeks.append(rows)

    this_week = by_week.get(current, [])
    if any(e["running"] for e in ranked):
        latest = _per_point(*sums([h for h in this_week if h in held and held[h]["running"]]), PART_POINTS)
    else:
        latest = _per_point(*sums(this_week), NOW_POINTS)

    course: List[List[Optional[float]]] = []
    normal: List[float] = []
    if measured:
        percent_totals, spent_totals = _totals(percent), _totals(spent)
        marked = _totals([first + i in held for i in range(len(percent))])
        for end in range(now_hour - VALUE_WEEKS * WEEK_HOURS, now_hour + 1, COURSE_STEP):
            low = min(max(end - COURSE_HOURS - first, 0), len(percent))
            high = min(max(end - first, 0), len(percent))
            value = _per_point(percent_totals[high] - percent_totals[low], spent_totals[high] - spent_totals[low],
                               COURSE_POINTS)
            course.append([end * HOUR, value])
            if (value is not None and marked[high] == marked[low]
                    and (since is None or end - COURSE_HOURS >= since)):
                normal.append(value)
    usual_range = None
    if len(normal) >= RANGE_VALUES:
        tenths = statistics.quantiles(normal, n=10, method="inclusive")
        usual_range = [round(tenths[0], 3), round(tenths[-1], 3)]

    usual = [h for h in measured if h not in held and (since is None or h >= since)]
    return {"reset": current, "now": latest, "usual": _per_point(*sums(usual), NOW_POINTS),
            "weeks": [row for rows in weeks[-VALUE_WEEKS:] for row in rows],
            "course": course, "usual_range": usual_range}


def project_points(first: int, gains: Hours, tokens: Iterable[Tuple[int, Optional[str], float]], span: range,
                   bounds: Sequence[int]) -> Optional[Dict[Optional[str], float]]:
    """The points measured in the hours of `span`, shared out over the projects; None under `NOW_POINTS`.

    `gains` are the hours of `measured_hours` from `first` on, `tokens` holds (epoch hour, project, weighted
    tokens). The hours in `bounds` cut the span where a percent brought another amount of tokens: each part is
    shared out by its own tokens. Points of a part without tokens go to all in proportion, so that the sum
    stays that of the points measured.
    """
    measured = {first + i: gain for i, gain in enumerate(gains) if gain is not None and first + i in span}
    total = sum(measured.values())
    if round(total, 6) < NOW_POINTS:
        return None
    cuts = sorted(bounds)
    points: Dict[int, float] = {}
    for hour, gain in measured.items():
        part = bisect_right(cuts, hour)
        points[part] = points.get(part, 0.0) + gain
    parts: Dict[int, Dict[Optional[str], float]] = {}
    for hour, project, amount in tokens:
        if hour in measured:
            found = parts.setdefault(bisect_right(cuts, hour), {})
            found[project] = found.get(project, 0.0) + amount
    shares: Dict[Optional[str], float] = {}
    for part, found in parts.items():
        used = sum(found.values())
        for project, amount in found.items():
            shares[project] = shares.get(project, 0.0) + (points[part] * amount / used if used > 0 else 0.0)
    given = sum(shares.values())
    if given <= 0:
        return None
    return {project: share * total / given for project, share in shares.items()}


def _amount(value: object) -> bool:
    return _number(value) and value >= 0


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def read_values(saved: object, reset: Optional[float]) -> Optional[Dict[str, object]]:
    """The valid values of the loaded ``percent_value.json``; anyone may have edited it, and it may be old.

    `reset` is that of the running week: values written for an earlier one are not those of now.
    """
    if not isinstance(saved, dict):
        return None

    def running(stored: object) -> bool:
        return reset is not None and _number(stored) and abs(stored - reset) <= RESET_TOLERANCE_SECONDS

    weeks = []
    for row in _list(saved.get("weeks")):
        if not (isinstance(row, dict) and all(_amount(row.get(k)) for k in ("reset", "value", "points", "tokens"))
                and row.get("changed") in (None, "more", "less")):
            continue
        share = row.get("opus_share")
        weeks.append({"reset": row["reset"], "value": row["value"], "points": row["points"], "tokens": row["tokens"],
                      "opus_share": share if _amount(share) and share <= 1 else None,
                      "changed": row.get("changed"), "running": running(row["reset"])})
    spread = saved.get("usual_range")
    if not (isinstance(spread, list) and len(spread) == 2 and all(map(_amount, spread)) and spread[0] <= spread[1]):
        spread = None
    return {
        "now": saved.get("now") if running(saved.get("reset")) and _amount(saved.get("now")) else None,
        "usual": saved.get("usual") if _amount(saved.get("usual")) else None,
        "weeks": weeks[-3 * VALUE_WEEKS:],  # a week has up to three entries
        "course": [[p[0], p[1]] for p in _list(saved.get("course"))
                   if isinstance(p, list) and len(p) == 2 and _amount(p[0]) and (p[1] is None or _amount(p[1]))
                   ][-(VALUE_WEEKS * WEEK_HOURS // COURSE_STEP + 1):],
        "usual_range": spread,
    }
