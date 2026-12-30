"""Announced periods, and past weeks as Claude would have reported them in the tariff of another week.

The tariff of an hour is how much usage in it counts against normal: the factor of the period that holds it,
else 1.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Dict, List, NamedTuple, Optional, Sequence, Tuple

if TYPE_CHECKING:
    from .forecast import WeekHistory

WEEK_HOURS = 168
OVER_THRESHOLD = 100.0  # percent: the limit
# Around an announced period the search is less exact than the list: a shorter overhang is its own error.
EDGE_SECONDS = 24 * 3600
# A found period this close to an own one is the same change: the search finds it again across the hours left out.
NEAR_SECONDS = 24 * 3600
# How far beyond now a lasting change is written out: as long as the usage per hour is kept.
LASTING_AHEAD_SECONDS = 400 * 86400


class Period(NamedTuple):
    start: int      # epoch seconds, a full hour
    end: int        # epoch seconds, a full hour
    factor: float   # 0.5: usage counts half


class Source(NamedTuple):
    """A period as it is shown: with its own factor and where it comes from."""

    start: int
    end: int
    factor: float
    source: str  # "announced", "own" or "detected"


class Periods(NamedTuple):
    converting: Sequence[Period]  # ascending, without overlap: what the past is converted with
    shown: Sequence[Source]       # by start
    lasting: Sequence[Tuple[int, float]] = ()  # own changes without an end, as (start, factor)


# Only periods that hold for every model and plan without a break; ascending, without overlap.
ANNOUNCED = (
    # https://support.claude.com/en/articles/19096155-holiday-2026-usage-promotion
    Period(start=1797879600, end=1799020800, factor=0.5),   # 2026-12-21 19:00 to 2027-01-04 00:00 UTC
)


def announced_sources(periods: Sequence[Period]) -> List[Source]:
    return [Source(*period, "announced") for period in periods]


def _outside(period: Period, taken: Sequence[Period]) -> List[Period]:
    """The parts of `period` that none of `taken` holds."""
    parts = [period]
    for other in taken:
        parts = [Period(start, end, part.factor) for part in parts
                 for start, end in ((part.start, min(part.end, other.start)), (max(part.start, other.end), part.end))
                 if start < end]
    return parts


def reaches(start: int, end: int, own: Sequence[Period]) -> bool:
    """Whether a found period lies over one of the own ones or comes within a day of it."""
    return any(start <= other.end + NEAR_SECONDS and end >= other.start - NEAR_SECONDS for other in own)


def combined(announced: Sequence[Period], found: Sequence[Period], own: Sequence[Period] = (),
             lasting: Sequence[Tuple[int, float]] = (), now: float = 0) -> Periods:
    """The announced periods, the found ones in the hours the list leaves to them, and the user's own.

    An own period counts in its hours instead of the list; `lasting` changes, (start, factor), count on top
    from their start on. A found period next to an own one is left out.
    """
    taken = list(announced)
    added: List[Period] = []
    for period in sorted(found):
        if reaches(period.start, period.end, own):
            continue
        for part in _outside(period, taken):
            edge = (part.start == period.start and any(a.start == part.end for a in announced)
                    or part.end == period.end and any(a.end == part.start for a in announced))
            if not (edge and part.end - part.start < EDGE_SECONDS):
                added.append(part)
                taken.append(part)
    # One that own periods cover in full counts in no hour, so nothing is said about it.
    listed = [period for period in announced if _outside(period, sorted(own))]
    shown = sorted(announced_sources(listed) + [Source(*period, "own") for period in own]
                   + [Source(*part, "detected") for part in added])
    if not (added or own or lasting):
        return Periods(announced, shown)
    return Periods(_converting([own, announced, added], lasting, now), shown, tuple(sorted(lasting)))


def _converting(layers: Sequence[Sequence[Period]], lasting: Sequence[Tuple[int, float]],
                now: float) -> Tuple[Period, ...]:
    """One list without overlap: in every hour the first of `layers` that holds it, times the lasting changes."""
    week = WEEK_HOURS * 3600
    ongoing = [Period(start, start + week * max(1, -int(-(now + LASTING_AHEAD_SECONDS - start) // week)), factor)
               for start, factor in lasting]
    edges = sorted({edge for periods in (*layers, ongoing) for p in periods for edge in (p.start, p.end)})
    result: List[Period] = []
    for start, end in zip(edges, edges[1:]):
        factor = next((p.factor for periods in layers for p in periods if p.start <= start < p.end), 1.0)
        for change in ongoing:
            if change.start <= start < change.end:
                factor *= change.factor
        factor = round(factor, 6)  # 10 * 0.1 is one again, and neighbours stay equal
        if factor == 1:
            continue
        last = result[-1] if result else None
        if last and last.end == start and last.factor == factor:
            result[-1] = last._replace(end=end)
        else:
            result.append(Period(start, end, factor))
    return tuple(result)


def first_hour(start: int) -> int:
    """Epoch hour a window starts in; resets arrive at :00 or one second before."""
    return (start + 1800) // 3600


def tariffs(periods: Sequence[Period], hour: int, count: int) -> List[float]:
    """Tariff of `count` hours from epoch hour `hour` on."""
    result = [1.0] * count
    for period in periods:
        for i in range(max(0, period.start // 3600 - hour), min(count, period.end // 3600 - hour)):
            result[i] = period.factor
    return result


def tariff_at(now: float, periods: Sequence[Period]) -> float:
    return tariffs(periods, int(now // 3600), 1)[0]


def week_periods(start: int, now: float, periods: Sequence[Source]) -> List[Dict[str, object]]:
    """The periods that touch the week at `start`, each with its phase at `now`."""
    begin = first_hour(start) * 3600
    end = begin + WEEK_HOURS * 3600
    return [{**period._asdict(),
             "phase": "upcoming" if now < period.start else "running" if now < period.end else "ended"}
            for period in periods if period.start < end and period.end > begin]


def with_own(state: Optional[Dict[str, object]], factor: float, periods: Periods, week_start: int, now: float,
             since: float) -> Optional[Dict[str, object]]:
    """The `metering` state of the week with what the user's own entries convert beyond it.

    Added are own periods that ended before the week but after `since`, and the lasting changes as `changes`.
    None as long as there is nothing to say. A factor of 1 is said too: it keeps a period from being converted,
    and a found one is gone from the findings by then.
    """
    begin = first_hour(week_start) * 3600
    past = [{**period._asdict(), "phase": "ended"} for period in periods.shown
            if period.source == "own" and since < period.end <= begin]
    changes = [{"start": start, "factor": change} for start, change in periods.lasting
               if start < begin + WEEK_HOURS * 3600]
    if state is None:
        if not (past or changes):
            return None
        state = {"factor": factor, "repriced_weeks": 0, "periods": []}
    shown = sorted(past + state["periods"], key=lambda period: period["start"])  # type: ignore[operator, index]
    return {**state, "periods": shown, "changes": changes}


def rest_rate(start: int, now_h: float, periods: Sequence[Period]) -> float:
    """What one normal point of the hours after `now_h` counts in the week at `start`: their mean tariff."""
    rest = tariffs(periods, first_hour(start), WEEK_HOURS)[min(int(now_h), WEEK_HOURS - 1):]
    return sum(rest) / len(rest)


def even_week(start: int, periods: Sequence[Period]) -> List[float]:
    """An even week that just reaches 100 % at its end, in the tariff of the week at `start` (169 values)."""
    heights = [0.0]
    for tariff in tariffs(periods, first_hour(start), WEEK_HOURS):
        heights.append(heights[-1] + tariff)
    return [100.0 * height / heights[-1] for height in heights]


def stop_hour(hourly: Sequence[float]) -> Optional[int]:
    """First hour index from which a week stayed at the limit until its end; None if it did not end there."""
    if hourly[-1] < OVER_THRESHOLD:
        return None
    stop = len(hourly) - 1
    while stop and hourly[stop - 1] >= OVER_THRESHOLD:
        stop -= 1
    return stop


def as_reported(log_hours: Optional[Dict[str, object]],
                periods: Sequence[Period]) -> Optional[Dict[str, object]]:
    """Log activity with every hour weighted by its own tariff, as it counted when it happened."""
    if not log_hours or not periods:
        return log_hours
    values: Sequence[float] = log_hours.get("values") or []  # type: ignore[assignment]
    own = tariffs(periods, int(log_hours.get("start_hour", 0)), len(values))  # type: ignore[call-overload]
    return {**log_hours, "values": [v * t for v, t in zip(values, own)]}


def _converted(week: WeekHistory, own: List[float], target: List[float], base: int,
               values: Sequence[float]) -> WeekHistory:
    begin = first_hour(week.resets_at) - WEEK_HOURS
    old = week.hourly
    first = next((h for h, value in enumerate(old) if value > 0), 0)
    new = [old[0]]
    for h in range(1, len(old)):
        gain = old[h] - old[h - 1]
        if h == first:      # the first value holds the hours before it, measured or not
            offset = begin - base
            # A log that misses some of these hours does not say how the usage was spread over them.
            activity = list(values[offset:offset + h]) if 0 <= offset <= len(values) - h else []
            if sum(activity) <= 0:
                activity = [1.0] * h
            wanted = sum(a * t for a, t in zip(activity, target))
            counted = sum(a * t for a, t in zip(activity, own))
            new.append(old[h] * wanted / counted)
        elif gain >= 0:
            new.append(new[-1] + gain * target[h - 1] / own[h - 1])
        else:               # a reset in mid-week: fall in the same proportion, so that 0 stays 0
            new.append(new[-1] * old[h] / old[h - 1])
    return replace(week, hourly=new)


def in_tariff_of(start: int, weeks: Sequence[WeekHistory], log_hours: Optional[Dict[str, object]],
                 periods: Sequence[Period], target: Optional[Sequence[float]] = None
                 ) -> Tuple[List[WeekHistory], Optional[Dict[str, object]], int]:
    """(weeks, log hours, converted weeks) as if every past hour had had the tariff of the week at `start`.

    The second value weights every log hour with the tariff of its hour of the week in that week.
    `target` gives the 168 tariffs to convert to instead of those of the week at `start`.
    """
    if not periods:
        return list(weeks), log_hours, 0
    target = list(target) if target is not None else tariffs(periods, first_hour(start), WEEK_HOURS)
    base = int(log_hours.get("start_hour", 0)) if log_hours else 0
    values: Sequence[float] = (log_hours.get("values") or []) if log_hours else []  # type: ignore[assignment]
    result: List[WeekHistory] = []
    repriced = 0
    for week in weeks:
        own = tariffs(periods, first_hour(week.resets_at) - WEEK_HOURS, WEEK_HOURS)
        if own == target:
            result.append(week)     # as it is: a multiplication by 1 could change the last bit
            continue
        repriced += 1
        result.append(_converted(week, own, target, base, values))
    # Not tied to converted weeks: weeks known only from the log need the target tariff too.
    if values and any(tariff != 1.0 for tariff in target):
        shift = base - first_hour(start)
        log_hours = {**log_hours, "values": [v * target[(shift + i) % WEEK_HOURS]  # type: ignore[dict-item]
                                             for i, v in enumerate(values)]}
    return result, log_hours, repriced


def in_normal(weeks: Sequence[WeekHistory], log_hours: Optional[Dict[str, object]],
              periods: Sequence[Period]) -> List[WeekHistory]:
    """The weeks as Claude would have reported them without any period.

    No hour would have been reported beyond the limit, so each is held at it.
    """
    if not periods:
        return list(weeks)
    converted, _, _ = in_tariff_of(0, weeks, log_hours, periods, [1.0] * WEEK_HOURS)
    result: List[WeekHistory] = []
    for week in converted:
        hourly = [min(OVER_THRESHOLD, value) for value in week.hourly]
        stop = stop_hour(hourly)
        # A week that stopped at the reported 100 % can stand lower here (factor above 1), it stopped all the same.
        result.append(replace(week, hourly=hourly, stop_idx=week.stop_idx if stop is None else stop))
    return result
