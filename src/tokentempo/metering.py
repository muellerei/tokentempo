"""Announced periods, and past weeks as Claude would have reported them in the tariff of another week.

The tariff of an hour is how much usage in it counts against normal: the factor of the period that holds it,
else 1.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Dict, List, NamedTuple, Optional, Protocol, Sequence, Tuple, TypeVar

WEEK_HOURS = 168


class Period(NamedTuple):
    start: int      # epoch seconds, a full hour
    end: int        # epoch seconds, a full hour
    factor: float   # 0.5: usage counts half


# Only periods that hold for every model and plan without a break; ascending, without overlap.
ANNOUNCED = (
    # https://support.claude.com/en/articles/19096155-holiday-2026-usage-promotion
    Period(start=1797879600, end=1799020800, factor=0.5),   # 2026-12-21 19:00 to 2027-01-04 00:00 UTC
)


class Week(Protocol):
    resets_at: int
    hourly: List[float]     # cumulative percent per hour index 0..168


AnyWeek = TypeVar("AnyWeek", bound=Week)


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


def even_week(start: int, periods: Sequence[Period]) -> List[float]:
    """An even week that just reaches 100 % at its end, in the tariff of the week at `start` (169 values)."""
    heights = [0.0]
    for tariff in tariffs(periods, first_hour(start), WEEK_HOURS):
        heights.append(heights[-1] + tariff)
    return [100.0 * height / heights[-1] for height in heights]


def as_reported(log_hours: Optional[Dict[str, object]],
                periods: Sequence[Period]) -> Optional[Dict[str, object]]:
    """Log activity with every hour weighted by its own tariff, as it counted when it happened."""
    if not log_hours or not periods:
        return log_hours
    values: Sequence[float] = log_hours.get("values") or []  # type: ignore[assignment]
    own = tariffs(periods, int(log_hours.get("start_hour", 0)), len(values))  # type: ignore[call-overload]
    return {**log_hours, "values": [v * t for v, t in zip(values, own)]}


def _converted(week: AnyWeek, own: List[float], target: List[float], base: int,
               values: Sequence[float]) -> AnyWeek:
    begin = first_hour(week.resets_at) - WEEK_HOURS
    old = week.hourly
    first = next((h for h, value in enumerate(old) if value > 0), 0)
    new = [old[0]]
    for h in range(1, len(old)):
        gain = old[h] - old[h - 1]
        if h == first:      # the first value holds the hours before it, measured or not
            activity = [values[begin - base + i] if 0 <= begin - base + i < len(values) else 0.0
                        for i in range(h)]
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


def in_tariff_of(start: int, weeks: Sequence[AnyWeek], log_hours: Optional[Dict[str, object]],
                 periods: Sequence[Period]) -> Tuple[List[AnyWeek], Optional[Dict[str, object]], int]:
    """(weeks, log hours, converted weeks) as if every past hour had had the tariff of the week at `start`.

    The second value weights every log hour with the tariff of its hour of the week in that week.
    """
    if not periods:
        return list(weeks), log_hours, 0
    target = tariffs(periods, first_hour(start), WEEK_HOURS)
    base = int(log_hours.get("start_hour", 0)) if log_hours else 0
    values: Sequence[float] = (log_hours.get("values") or []) if log_hours else []  # type: ignore[assignment]
    result: List[AnyWeek] = []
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
