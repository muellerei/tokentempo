"""Daily bench: how well each rule of the weekly forecast would have hit, without looking ahead.

Every case sees only the data up to its own start: `k` comes from measured hours before the start
(the tested week counts only when no finished measured week exists, and then only up to the start),
the heights of earlier weeks never contain the target week. The result feeds the width of the
forecast band (`forecast.error_for_day`) and the `benchmark` command.
"""

from __future__ import annotations

import math
import statistics
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

from . import metering
from .forecast import (BLEND_BETA, EARLY_ELAPSED_PCT, MIN_SHARE, MIN_WEEKS_STAGE2, WEEK_HOURS, KnownPast, WeekHistory,
                       blend, cumulative_activity, finished_groups, first_measured_idx, hourly_series, log_values, measured_weeks,
                       miss, mix_error, open_at, recent_levels, same_window, upper_edge)
from .i18n import Translator
from .store import Sample

BENCH_VERSION = 2
CUTS = tuple(range(24, 157, 6))          # forecast hours of the candidate errors
GRID = tuple(range(0, WEEK_HOURS + 1, 6))  # start and target hours of the cases by distance
HINT_BETAS = (0.3, 0.4, 0.6, 0.7)
HINT_MIN_WEEKS = 4
HINT_MIN_GAIN = 2.0
JUMP_POINTS = 2.0
CANDIDATES = ("blend", "share", "amount", "linear", "previous_end", "mean_end")
_BETAS = {"blend": BLEND_BETA, "share": 1.0, "amount": 0.0}


class Case(NamedTuple):
    """One forecast from a measured start hour to a later measured hour of the same window."""
    window: int
    day: int                      # start day: 24-hour block from the window start
    distance: int                 # whole days between start and target hour
    error: float                  # points
    point: float
    actual: float
    share_value: Optional[float]  # the share rule's value for the target hour, None below 3 % share


Levels = Callable[[int], List[List[float]]]


def _mean(values: Sequence[float]) -> float:
    return statistics.mean(values)


def _round(values: Sequence[Optional[float]]) -> List[Optional[float]]:
    return [None if v is None else round(v, 3) for v in values]


def _log_weeks(log_hours: Optional[Dict[str, object]], current_start: Optional[int]) -> List[Tuple[int, List[float]]]:
    """Cumulative log activity of every full window before the current one (oldest first), no `k`."""
    if not log_hours or current_start is None:
        return []
    first_hour, values = log_values(log_hours)
    weeks: List[Tuple[int, List[float]]] = []
    n = 1
    while True:
        start = current_start - n * WEEK_HOURS * 3600
        offset = start // 3600 - first_hour
        if offset < 0:
            break
        if offset + WEEK_HOURS <= len(values) and sum(values[offset:offset + WEEK_HOURS]) > 0:
            weeks.append((start + WEEK_HOURS * 3600, cumulative_activity(values, offset)))
        n += 1
    return sorted(weeks)


def _predictions(used: float, h: int, past: Sequence[Sequence[float]]) -> Dict[str, Optional[float]]:
    out: Dict[str, Optional[float]] = {name: blend(used, past, h, beta) for name, beta in _BETAS.items()}
    out["linear"] = used / h * WEEK_HOURS
    return out


def _case_predictions(history: KnownPast, i: int, used: float, h: int,
                      past: Sequence[Sequence[float]]) -> Dict[str, Optional[float]]:
    """All candidates for one case of measured week i: forecast at hour h from `used` and the earlier weeks `past`."""
    out: Dict[str, Optional[float]] = dict(_predictions(used, h, past))
    out["previous_end"] = history.measured[i - 1].end_value if i >= 1 else None
    out["mean_end"] = _mean([w[-1] for w in past])
    return out


class _Sink:
    """Collected relative errors per candidate: by day (index 0 = day 1) and by week."""

    def __init__(self) -> None:
        self.day: Dict[str, List[List[float]]] = {n: [[] for _ in range(6)] for n in CANDIDATES}
        self.week: Dict[str, Dict[str, List[float]]] = {n: {} for n in CANDIDATES}

    def add(self, name: str, resets_at: int, h: int, error: float) -> None:
        self.day[name][h // 24 - 1].append(error)
        self.week[name].setdefault(str(resets_at), []).append(error)

    def by_day(self, name: str) -> List[Optional[float]]:
        return _round([_mean(v) if v else None for v in self.day[name]])

    def by_week(self, name: str) -> Dict[str, float]:
        return {k: round(_mean(v), 3) for k, v in sorted(self.week[name].items())}


def _log_cases(weeks: Sequence[Tuple[int, List[float]]], measured_resets: Sequence[int]
               ) -> Iterator[Tuple[int, List[float], Sequence[Sequence[float]], bool]]:
    """Log weeks with enough earlier weeks and an end above zero: reset, levels, earlier levels, counted.

    `counted` is False for a week that also exists as a measured week; the measured form counts instead.
    """
    for j, (resets_at, levels) in enumerate(weeks):
        past = recent_levels(weeks[:j])
        if len(past) < MIN_WEEKS_STAGE2 or levels[-1] <= 0:
            continue
        yield resets_at, levels, past, not any(same_window(resets_at, r) for r in measured_resets)


def _measured_cases(history: KnownPast, hours: Sequence[int]
                    ) -> Iterator[Tuple[int, WeekHistory, int, Sequence[Sequence[float]]]]:
    """Measured weeks with an end above zero at each hour they measured and have enough earlier weeks for."""
    for i, week in enumerate(history.measured):
        if week.end_value <= 0:
            continue
        start = week.resets_at - WEEK_HOURS * 3600
        for h in hours:
            if not week.measured_at(h) or not open_at(week, h):
                continue
            past = history.levels(i, start, week.hourly, h)
            if len(past) >= MIN_WEEKS_STAGE2:
                yield i, week, h, past


def _score_log_weeks(weeks: Sequence[Tuple[int, List[float]]], pooled: _Sink, only_log: _Sink,
                     measured_resets: Sequence[int]) -> None:
    for resets_at, levels, past, counted in _log_cases(weeks, measured_resets):
        end = levels[-1]
        for h in CUTS:
            for name, point in _predictions(levels[h], h, past).items():
                if point is None:
                    continue
                error = abs(point - end) / end * 100
                only_log.add(name, resets_at, h, error)
                if counted:
                    pooled.add(name, resets_at, h, error)


def _score_measured_weeks(history: KnownPast, sink: _Sink) -> Dict[float, List[float]]:
    """Candidate errors on measured weeks; returns the mean point error per week for each hint beta."""
    point_errors: Dict[float, List[float]] = {beta: [] for beta in (BLEND_BETA,) + HINT_BETAS}
    week_points: Dict[int, Dict[float, List[float]]] = {}
    for i, week, h, past in _measured_cases(history, CUTS):
        end = week.end_value
        used = week.hourly[h]
        predictions = _case_predictions(history, i, used, h, past)
        for name, point in predictions.items():
            if point is not None:
                sink.add(name, week.resets_at, h, miss(point, end, week.stop_idx is not None) / end * 100)
        if predictions["blend"] is not None:
            points = week_points.setdefault(i, {beta: [] for beta in point_errors})
            for beta in points:
                point = blend(used, past, h, beta)
                if point is not None:
                    points[beta].append(miss(point, end, week.stop_idx is not None))
    for i in sorted(week_points):
        if week_points[i][BLEND_BETA]:
            for beta, errors in week_points[i].items():
                point_errors[beta].append(_mean(errors))
    return point_errors


def _first_day_value(used: float, past: Sequence[Sequence[float]], h: int) -> Optional[float]:
    """The weekly forecast in its first day, as the forecast makes it: the blend with its floor. The share rule
    stands in only without comparable weeks, from 10 % of the week on; the bench always has some, so it never does."""
    point = blend(used, past, h)
    if point is not None or any(w[-1] > 0 for w in past):
        return point
    if 100.0 * h / WEEK_HOURS < EARLY_ELAPSED_PCT:
        return None
    share = _share(past, h)
    return used / share if share is not None and share >= MIN_SHARE else None


def _first_day_by_hour(log_weeks: Sequence[Tuple[int, List[float]]], history: KnownPast) -> List[Dict[str, object]]:
    """Mean relative error per hour 1 to 24 of the week, over the weeks that have a value at that hour."""
    hours = range(1, 25)
    errors: Dict[int, List[float]] = {h: [] for h in hours}
    weeks = {h: 0 for h in hours}
    for _, levels, past, counted in _log_cases(log_weeks, [w.resets_at for w in history.measured]):
        if counted:
            for h in hours:
                weeks[h] += 1
                point = _first_day_value(levels[h], past, h)
                if point is not None:
                    errors[h].append(abs(point - levels[-1]) / levels[-1] * 100)
    for _, week, h, past in _measured_cases(history, hours):
        weeks[h] += 1
        point = _first_day_value(week.hourly[h], past, h)
        if point is not None:
            error = miss(point, week.end_value, week.stop_idx is not None)
            errors[h].append(error / week.end_value * 100)
    return [{"h": h, "e": round(_mean(errors[h]), 3) if errors[h] else None, "n": len(errors[h]), "of": weeks[h]}
            for h in hours]


def _hint(point_errors: Dict[float, List[float]]) -> Optional[Dict[str, float]]:
    base = point_errors[BLEND_BETA]
    if len(base) < HINT_MIN_WEEKS:
        return None
    best: Optional[Dict[str, float]] = None
    for beta in HINT_BETAS:
        gain = _mean(base) - _mean(point_errors[beta])
        if gain > HINT_MIN_GAIN and (best is None or gain > best["gain"]):
            best = {"beta": beta, "gain": round(gain, 3), "weeks": len(base)}
    return best


def _share(past: Sequence[Sequence[float]], h: float) -> Optional[float]:
    ratios = [w[int(h)] / w[-1] for w in past if w[-1] > 0]
    return _mean(ratios) if ratios else None


def _cases_by_distance(week: WeekHistory, last_h: int, levels_at: Levels) -> Tuple[List[Case], int]:
    """Every case from a measured start hour to a later measured hour of the same window, and the skipped count."""
    resets_at, hourly = week.resets_at, week.hourly
    cases: List[Case] = []
    skipped = 0
    for s in GRID:
        if s >= WEEK_HOURS or s < week.first_idx or s > last_h or not open_at(week, s):
            continue
        past: Optional[List[List[float]]] = None
        for t in GRID:
            if t <= s or t > min(WEEK_HOURS, last_h):
                continue
            if past is None:
                past = levels_at(s)
            used, actual = hourly[s], hourly[t]
            point = blend(used, past, s, target_h=t)
            if point is None:
                skipped += 1
                continue
            share_start, share_target = _share(past, s), _share(past, t)
            share_value = None
            if share_start is not None and share_target is not None and share_start >= MIN_SHARE:
                share_value = used * share_target / share_start
            stopped = week.stop_idx is not None and t >= week.stop_idx
            cases.append(Case(resets_at, s // 24, math.ceil((t - s) / 24), miss(point, actual, stopped), point, actual,
                              share_value))
    return cases, skipped


def _distance_table(cases: Sequence[Case]) -> Dict[str, Dict[str, float]]:
    """e(h) and n(h): mean over start days of each start day's mean error; n counts start days."""
    per_day: Dict[Tuple[int, int, int], List[float]] = {}
    for case in cases:
        per_day.setdefault((case.window, case.day, case.distance), []).append(case.error)
    by_distance: Dict[int, List[float]] = {}
    for (_, _, distance), errors in per_day.items():
        by_distance.setdefault(distance, []).append(_mean(errors))
    return {str(h): {"e": round(_mean(v), 3), "n": len(v)} for h, v in sorted(by_distance.items())}


def case_hits(cases: Sequence[Case]) -> Dict[Tuple[int, int], List[int]]:
    """Per start day (window, day) one 0 or 1 per case: the measured value lies under the upper band edge.

    The edge of a case uses e(h) from the start days before its own only, so no case helps set its own band.
    """
    instances = sorted({(c.window, c.day) for c in cases})
    seen: Dict[int, List[float]] = {}   # distance -> mean error of every earlier start day
    hits: Dict[Tuple[int, int], List[int]] = {}
    for instance in instances:
        mine = [c for c in cases if (c.window, c.day) == instance]
        for case in mine:
            known = seen.get(case.distance, [])
            error = mix_error(case.distance, case.point, (len(known), _mean(known)) if known else None)
            hits.setdefault(instance, []).append(1 if case.actual <= upper_edge(case.point, case.share_value, error) else 0)
        per_distance: Dict[int, List[float]] = {}
        for case in mine:
            per_distance.setdefault(case.distance, []).append(case.error)
        for distance, errors in per_distance.items():
            seen.setdefault(distance, []).append(_mean(errors))
    return hits


def coverage_by_day(cases: Sequence[Case]) -> List[Optional[float]]:
    """Share of cases per start weekday (0 to 6) whose measured value lies under the upper band edge."""
    per_day: Dict[int, List[int]] = {}
    for (_, day), hits in case_hits(cases).items():
        per_day.setdefault(day, []).extend(hits)
    return [round(sum(per_day[d]) / len(per_day[d]), 3) if d in per_day else None for d in range(7)]


def jump_share(samples: Sequence[Sample], now: float,
               periods: Sequence[metering.Period] = ()) -> Dict[str, object]:
    """Share of the week's use that arrived in jumps of two points or more between two samples.

    Upper estimate: a long run with many subagents or a change of source can look like a jump.

    Only hours in the normal tariff count. Converting would not work: at half rate every step of one whole
    point would become a jump of two.
    """
    def normal(hour: int, reading: Sample) -> bool:
        """Whether every hour from epoch hour `hour` up to the reading ran at the normal rate."""
        last = int((reading[0] - 1) // 3600)
        return all(tariff == 1.0 for tariff in metering.tariffs(periods, hour, last - hour + 1))

    by_week: Dict[str, float] = {}
    jumps_total = used_total = 0.0
    for group in finished_groups(samples, now):
        ordered = sorted(group)
        pairs = list(zip(ordered, ordered[1:]))
        rises = [b[1] - a[1] for a, b in pairs if normal(int(a[0] // 3600), b)]
        week_start = metering.first_hour(ordered[0][2] - WEEK_HOURS * 3600)
        first_counts = normal(week_start, ordered[0])   # the first reading holds every hour before it
        if first_counts and len(rises) == len(pairs):
            used = max(s[1] for s in ordered)
        else:       # the maximum also holds the hours that do not count
            used = sum(rise for rise in rises if rise > 0) + (ordered[0][1] if first_counts else 0.0)
        if used <= 0:
            continue
        jumps = sum(rise for rise in rises if rise >= JUMP_POINTS)
        by_week[str(max(s[2] for s in group))] = round(jumps / used, 3)
        jumps_total += jumps
        used_total += used
    return {"total": round(jumps_total / used_total, 3) if used_total > 0 else None, "by_week": by_week}


def _current_window(samples: Sequence[Sample], now: float) -> Tuple[Optional[int], List[Sample]]:
    """Reset of the running window and its samples (None without any sample to anchor on)."""
    if not samples:
        return None, []
    latest = max(s[2] for s in samples)
    if latest > now:
        return latest, [s for s in samples if same_window(s[2], latest)]
    while latest <= now:
        latest += WEEK_HOURS * 3600
    return latest, []


def listed(periods: Sequence[metering.Period]) -> List[Dict[str, object]]:
    """Periods as the bench result and the collector state keep them."""
    return [period._asdict() for period in periods]


def run(samples: Sequence[Sample], log_hours: Optional[Dict[str, object]], now: float,
        periods: Sequence[metering.Period] = ()) -> Dict[str, object]:
    # Every week, the running one too, is scored in the normal tariff: the errors then do not depend on a period.
    measured = metering.in_normal(measured_weeks(samples, now), log_hours, periods)
    history = KnownPast(measured, log_hours)
    reset, current_samples = _current_window(samples, now)
    current_start = reset - WEEK_HOURS * 3600 if reset is not None else None
    log_weeks = _log_weeks(log_hours, current_start)

    pooled, only_log = _Sink(), _Sink()
    _score_log_weeks(log_weeks, pooled, only_log, [w.resets_at for w in measured])
    point_errors = _score_measured_weeks(history, pooled)

    cases: List[Case] = []
    skipped = 0
    for i, week in enumerate(measured):
        start = week.resets_at - WEEK_HOURS * 3600
        found, missed = _cases_by_distance(week, WEEK_HOURS,
                                           lambda s, i=i, week=week, start=start: history.levels(
                                               i, start, week.hourly, s))
        cases += found
        skipped += missed
    if reset is not None and current_start is not None and current_samples:
        now_h = max(0.0, min(float(WEEK_HOURS), (now - current_start) / 3600))
        reported = WeekHistory(reset, hourly_series(current_samples, current_start, int(math.floor(now_h))),
                               first_measured_idx(current_samples, current_start))
        current = metering.in_normal([reported], log_hours, periods)[0]
        n = len(measured)
        if len(current.hourly) > current.first_idx + 1:
            found, missed = _cases_by_distance(current, len(current.hourly) - 1,
                                               lambda s: history.levels(n, current_start, current.hourly, s))
            cases += found
            skipped += missed

    candidates: Dict[str, Dict[str, object]] = {}
    for name in CANDIDATES:
        entry: Dict[str, object] = {"by_day": pooled.by_day(name), "by_week": pooled.by_week(name)}
        if name in _BETAS or name == "linear":
            entry["by_day_log"] = only_log.by_day(name)
        candidates[name] = entry
    return {"bench_version": BENCH_VERSION, "generated_at": int(now),
            "by_distance": _distance_table(cases), "candidates": candidates,
            "coverage_by_day": coverage_by_day(cases), "skipped": skipped, "hint": _hint(point_errors),
            "jump_share": jump_share(samples, now, periods), "first_day_by_hour": _first_day_by_hour(log_weeks, history),
            "periods": listed(periods)}


def format_table(data: Dict[str, object], t: Translator) -> str:
    """The bench result as text: error per candidate and day, coverage, first day by hour, hint, jumps."""
    lines = [t("bench.title"), ""]
    head = [t("bench.candidate")] + [t("bench.day", n=d) for d in range(1, 7)]
    rows = [head]
    for name, entry in data["candidates"].items():  # type: ignore[union-attr]
        rows.append([t(f"bench.name.{name}")] + [t.number(v, 1) if v is not None else "-" for v in entry["by_day"]])
    widths = [max(len(r[c]) for r in rows) for c in range(len(head))]
    for r in rows:
        lines.append("  ".join(cell.ljust(widths[c]) if c == 0 else cell.rjust(widths[c]) for c, cell in enumerate(r)))
    lines += ["", t("bench.coverage") + ": " + "  ".join(
        f"{t('bench.day', n=d)} {t.pct(v * 100) if v is not None else '-'}"
        for d, v in enumerate(data["coverage_by_day"]))]  # type: ignore[arg-type]
    distance = data["by_distance"]
    if distance:
        lines.append(t("bench.distance") + ": " + "  ".join(
            t("bench.distance.item", h=h, e=t.number(v["e"], 1), n=v["n"])
            for h, v in distance.items()))  # type: ignore[union-attr]
    else:
        lines.append(t("bench.distance.none"))
    first_day = data.get("first_day_by_hour")
    if first_day:
        items = [t("bench.first_day.item", h=r["h"], e=t.number(r["e"], 1), n=r["n"], of=r["of"]) if r["e"] is not None
                 else t("bench.first_day.none", h=r["h"], n=r["n"], of=r["of"]) for r in first_day]  # type: ignore[union-attr]
        lines += ["", t("bench.first_day")] + ["  ".join(items[i:i + 6]) for i in range(0, len(items), 6)] + [""]
    hint = data["hint"]
    lines.append(t("bench.hint", beta=t.number(hint["beta"], 1), gain=t.number(hint["gain"], 1))  # type: ignore[index]
                 if hint else t("bench.hint.none"))
    jumps = data["jump_share"]["total"]  # type: ignore[index]
    lines.append(t("bench.jump", share=t.pct(jumps * 100) if jumps is not None else "-"))
    if data["skipped"]:
        lines.append(t("bench.skipped", n=data["skipped"]))
    return "\n".join(lines)
