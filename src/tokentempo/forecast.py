"""Trend status and forecasts for rate limit windows.

The weekly rhythm is learned continuously: an even-pace prior blended with weeks
rebuilt from Claude Code session logs (cold start) and measured weeks. The end of the week is
a blend of the amount earlier weeks still added and the share reached so far; the band width
follows the days left to the reset and the error the daily bench measured. A confidence value
(0..1) grows with the evidence but does not enter the width. Wherever a week is measured it
counts, however late tracking started: for the typical value, the heights of earlier weeks and
the backtested accuracy figure alike.
"""

from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from . import metering
from .metering import OVER_THRESHOLD, WEEK_HOURS
from .model import Window
from .store import RESET_TOLERANCE_SECONDS, Sample

HISTORY_DAYS = 70  # as far back as the forecast and the search for periods look

# Direction status, derived from factor = sustainable rate / expected rate.
STATUS_EARLY = "early"      # too early in the window for a forecast
STATUS_ROOM = "room"        # factor >= 1.25: room to spare
STATUS_ON_PACE = "onpace"   # 1 <= factor < 1.25: on pace
STATUS_EASE = "ease"        # factor < 1: limit would be reached before the reset
STATUS_LIMITED = "limited"  # limit reached

ROOM_FACTOR = 1.25
# The five-hour window, the week's share value as a point (without comparable weeks) and as upper band edge
# wait for this share of their time: all divide by a small fraction of the elapsed time (the straight line,
# the profile share, which reaches 3 % early through its even prior) and jump before it. The blend divides
# by the typical level instead, which has a floor, so it may go earlier.
EARLY_ELAPSED_PCT = 10.0

MIN_WEEKS_STAGE2 = 2
MIN_WEEKS_STAGE3 = 5
# A week counts as complete only if we observed it from (nearly) the start.
MAX_FIRST_SAMPLE_DELAY_HOURS = 48
MAX_FIRST_SAMPLE_USED_PCT = 10.0


def pace_factor(used: float, forecast_pct: float) -> float:
    """How much of the expected remaining usage still fits into the limit.

    1.0 means landing exactly on 100 % at the reset, 0.5 means you would have to halve your pace.
    """
    expected_remaining = forecast_pct - used
    if expected_remaining <= 0:
        return math.inf
    return max(0.0, OVER_THRESHOLD - used) / expected_remaining


def status_for(used: float, forecast_pct: float) -> str:
    if used >= OVER_THRESHOLD:
        return STATUS_LIMITED
    factor = pace_factor(used, forecast_pct)
    if factor < 1.0:
        return STATUS_EASE
    if factor < ROOM_FACTOR:
        return STATUS_ON_PACE
    return STATUS_ROOM


@dataclass
class WeekHistory:
    resets_at: int
    hourly: List[float]  # cumulative usage per hour index 0..168
    # First hour index with a measurement; earlier hours are unknown. 0 for fully observed weeks.
    first_idx: int = 0
    # First hour index from which the week stood at the limit to its end; what it would have used is unknown.
    stop_idx: Optional[int] = None

    @property
    def end_value(self) -> float:
        return self.hourly[-1]

    @property
    def last_idx(self) -> int:
        """Last hour index whose percent still says what was used."""
        return WEEK_HOURS if self.stop_idx is None else self.stop_idx

    def measured_at(self, h: float) -> bool:
        """Whether hour `h` lies in the measured part of this week (earlier hours are unknown)."""
        return h >= self.first_idx


@dataclass
class Forecast:
    window: str
    used: float
    elapsed: float
    status: str
    stage: int
    point: float
    factor: Optional[float] = math.inf  # None while the status is early: no forecast to pace against
    target_now: float = 0.0  # fair pace marker: expected usage by now when landing on 100 %
    low: Optional[float] = None
    high: Optional[float] = None
    curve: List[Tuple[float, float]] = field(default_factory=list)  # (hour index, pct)
    band: List[Tuple[float, float, float]] = field(default_factory=list)  # (hour, low, high)
    fair_curve: List[Tuple[float, float]] = field(default_factory=list)  # learned target path, empty = even pace
    limit_at: Optional[int] = None
    daily_budget: Optional[float] = None
    pace_24h: Optional[float] = None
    pace_avg_24h: Optional[float] = None
    pace_ratio: Optional[float] = None  # last 24 hours against the week's average, both in the normal tariff
    typical_now: Optional[float] = None
    typical_now_estimated: bool = False  # a week behind typical_now is estimated at this hour
    typical_weeks: Optional[int] = None  # how many weeks typical_now is the mean of; None without typical_now
    accuracy: Optional[float] = None
    weeks_of_history: int = 0
    confidence: float = 0.0  # 0..1, grows with every learned week
    log_weeks: int = 0       # weeks rebuilt from Claude Code session logs
    measured_days: float = 0.0  # own measured hours of all past weeks in the profile, in days
    current_hourly: List[float] = field(default_factory=list)
    # Hours [0, reconstructed_until) of current_hourly are estimated, not measured
    # (tracking started mid-week). reconstructed_value is the first measured value.
    reconstructed_until: float = 0.0
    reconstructed_value: float = 0.0
    pace_24h_estimated: bool = False
    # Week ends estimated from session logs for weeks without own measurements
    # (start-up only: real weeks replace them, older ones age out).
    estimated_weeks: List[Tuple[int, float]] = field(default_factory=list)
    past_weeks: List[Tuple[int, float]] = field(default_factory=list)
    # Percent per unit of session-log activity behind estimated_weeks; None without a basis.
    k: Optional[float] = None
    repriced_weeks: int = 0  # measured weeks behind the forecast that were converted to the running week's tariff
    tariff_now: float = 1.0  # how much usage counts now against normal (announced periods)
    # What `metering` says in the outputs; None while no period touches the week or a week behind it.
    metering_state: Optional[Dict[str, object]] = None


def hourly_series(samples: Sequence[Sample], start: int, hours: int) -> List[float]:
    """Step-interpolate samples to cumulative usage per hour index (0..hours)."""
    ordered = sorted(samples)
    series: List[float] = []
    index = 0
    value = 0.0
    for h in range(hours + 1):
        cutoff = start + h * 3600
        while index < len(ordered) and ordered[index][0] <= cutoff:
            value = ordered[index][1]
            index += 1
        series.append(value)
    return series


def same_window(resets_a: int, resets_b: int) -> bool:
    return abs(resets_a - resets_b) <= RESET_TOLERANCE_SECONDS


def finished_groups(samples: Sequence[Sample], now: float) -> List[List[Sample]]:
    groups: List[List[Sample]] = []
    for sample in sorted(samples, key=lambda s: (s[2], s[0])):
        if groups and same_window(groups[-1][-1][2], sample[2]):
            groups[-1].append(sample)
        else:
            groups.append([sample])
    return [g for g in groups if max(s[2] for s in g) <= now]


def observed_late(group: Sequence[Sample]) -> bool:
    start = max(s[2] for s in group) - WEEK_HOURS * 3600
    first = min(group)
    return (first[0] - start) / 3600 > MAX_FIRST_SAMPLE_DELAY_HOURS and first[1] > MAX_FIRST_SAMPLE_USED_PCT


def first_measured_idx(group: Sequence[Sample], start: int) -> int:
    """Hour index of a window's first measurement when it was observed late, else 0."""
    if not observed_late(group):
        return 0
    return min(WEEK_HOURS, max(0, int(math.ceil((min(group)[0] - start) / 3600))))


def measured_weeks(samples: Sequence[Sample], now: float) -> List[WeekHistory]:
    """Every finished window with at least one sample (oldest first).

    The last sample is its end value, however long before the reset it was taken: samples are
    stored only on change, so a gap after the last one means no change was seen.
    """
    weeks: List[WeekHistory] = []
    for group in finished_groups(samples, now):
        resets_at = max(s[2] for s in group)
        start = resets_at - WEEK_HOURS * 3600
        hourly = hourly_series(group, start, WEEK_HOURS)
        hourly[-1] = max(group)[1]
        weeks.append(WeekHistory(resets_at, hourly, first_measured_idx(group, start), metering.stop_hour(hourly)))
    return weeks


def completed_weeks(samples: Sequence[Sample], now: float) -> List[WeekHistory]:
    """Fully observed, finished windows (oldest first)."""
    return [w for w in measured_weeks(samples, now) if w.first_idx == 0]


def _interp(series: Sequence[float], h: float) -> float:
    if h <= 0:
        return series[0]
    if h >= len(series) - 1:
        return series[-1]
    lower = int(math.floor(h))
    frac = h - lower
    return series[lower] * (1 - frac) + series[lower + 1] * frac


MIN_BACKTEST_ERRORS = 3


BLEND_BETA = 0.5   # fixed: the daily bench only reports a better value, the core never picks one
MIN_SHARE = 0.03   # of the typical week end; a quieter start must not drive the factor up
MAX_BLEND_WEEKS = 10
BENCH_PRIOR_N = 7   # set, not measured: weight of the table against the measured error, in start days
# Error of the end-of-week forecast relative to the point, by whole days to the reset (day 1 to 6).
# Measured on 10 session-log weeks, 8 of them scored; the daily bench replaces it day by day with
# the error measured on the user's own weeks.
ERROR_BY_DAY = (0.41, 0.17, 0.09, 0.09, 0.09, 0.08)


def typical_level(past_levels: Sequence[Sequence[float]], now_h: float) -> Optional[float]:
    """Mean height of the past weeks at hour `now_h` (S̄), None without past weeks.

    The blend scales by this value and the "usual at this time" tile shows it, so both read one number.
    """
    if not past_levels:
        return None
    return statistics.mean(_interp(w, now_h) for w in past_levels)


def typical_estimated(levels: Sequence[Tuple[int, List[float], int, int]], now_h: float) -> bool:
    """Whether a week behind `typical_level` is estimated at hour `now_h` (the last weeks, like `recent_levels`)."""
    return any(now_h < entry[2] or now_h > entry[3] for entry in levels[-MAX_BLEND_WEEKS:])


def pace_so_far(used: float, typical: float, mean_end: float, beta: float = BLEND_BETA) -> float:
    """How this week runs against the typical one, damped by `beta` and with the floor of `blend`."""
    return (used / max(typical, MIN_SHARE * mean_end)) ** beta


def blend(used: float, past_levels: Sequence[Sequence[float]], now_h: float, beta: float = BLEND_BETA,
          target_h: Optional[float] = None) -> Optional[float]:
    """Forecast for `target_h` (default the reset): used plus the typical rest, scaled by the pace so far.

    Pure share (used / typical share) is too optimistic in a quiet week and too pessimistic in a strong
    one, pure amount ignores how this week runs. The exponent blends both. None without weeks to
    compare, or while the typical level so far is under the floor and nothing is used yet.
    """
    typical = typical_level(past_levels, now_h)
    if typical is None:
        return None
    so_far = [_interp(w, now_h) for w in past_levels]
    at_target = [w[-1] if target_h is None else _interp(w, target_h) for w in past_levels]
    mean_end = statistics.mean(w[-1] for w in past_levels)
    if mean_end <= 0:
        return None
    # A typical level under 3 % of the end is nearly random (one quiet hour of a few weeks) and dividing by it
    # would make one point of usage swing the forecast. The floor keeps it rough but steady: in a real week one
    # point of usage moved the floored blend by about 10 points, the share value at a 3 % profile share by 33.
    if typical < MIN_SHARE * mean_end and used <= 0:
        return None   # no own value yet: the formula would give 0 and "room forever"
    # A week with an early reset ends below where it stood at `now_h`; nothing can end below the present value.
    rest = max(0.0, statistics.mean(t - s for t, s in zip(at_target, so_far)))
    return used + rest * pace_so_far(used, typical, mean_end, beta)


def distance_days(now_h: float) -> int:
    """Whole days from `now_h` to the reset, 1 to 7."""
    return min(7, max(1, int(math.ceil((WEEK_HOURS - now_h) / 24))))


def table_error(distance: int, point: float) -> float:
    """Table value for a forecast `distance` days before the reset (day 0 counts as day 1), in points."""
    return ERROR_BY_DAY[max(1, 7 - distance) - 1] * point


MIN_HALF_WIDTH = 2.0   # points: the band is never narrower, a rule of thumb against looking more certain than the data allows


MAX_BENCH_ERROR = 100.0   # points: a measured error beyond the whole scale is a broken file, not a measurement


def mix_error(distance: int, point: float, measured: Optional[Tuple[int, float]]) -> float:
    """Typical error in points: the table weighed against `measured` (start days, mean error), if any."""
    table = table_error(distance, point)
    if measured is None or measured[0] <= 0:
        return table
    n, error = measured
    return (n * error + BENCH_PRIOR_N * table) / (n + BENCH_PRIOR_N)


def error_for_day(bench: Optional[Dict[str, object]], now_h: float, point: float, rate: float = 1.0) -> float:
    """Typical error in points of a forecast made `now_h` hours into the week, without a minimum width.

    Table B alone, or weighted with the measured error of the daily bench for this distance (the
    table counts as BENCH_PRIOR_N days). The bench is never trusted to be well formed.

    The bench measures in the normal tariff, `rate` brings its error into the tariff of the hours still to come.
    The table is a share of the point and so is in that tariff already.
    """
    distance = distance_days(now_h)
    try:
        entry = bench["by_distance"][str(distance)]  # type: ignore[index]
        n, error = int(entry["n"]), float(entry["e"])
        if n >= 0 and 0.0 <= error <= MAX_BENCH_ERROR:   # also false for nan
            return mix_error(distance, point, (n, error * rate))
    except (TypeError, KeyError, ValueError, OverflowError):   # OverflowError: n of inf or beyond float range
        pass
    return mix_error(distance, point, None)


def upper_edge(point: float, share_value: Optional[float], error: float) -> float:
    """Upper band edge: the point plus the half width, at least the share value."""
    edge = point + max(MIN_HALF_WIDTH, error)
    return edge if share_value is None else max(share_value, edge)


def lower_edge(used: float, point: float, error: float) -> float:
    """Lower band edge: the point minus the half width, never under what is already used."""
    return max(used, point - max(MIN_HALF_WIDTH, error))


def recent_levels(levels: Sequence[Tuple]) -> List[List[float]]:
    """The heights of the last weeks; entries are `(resets_at, hourly, ...)`."""
    return [entry[1] for entry in levels][-MAX_BLEND_WEEKS:]


def go_on_after_limit(levels: Sequence[Tuple], stops: Dict[int, int], even: Sequence[float]) -> List[Tuple]:
    """Weeks the limit stopped, continued like a forecast made at that hour, from the weeks it did not stop.

    Only the last of those count, as many as in the forecast. Without such a week `even`, a week that just
    reaches the limit, stands in. The result is not capped: after an early limit it can reach several hundred
    percent.
    """
    free = [entry[1] for entry in levels if entry[0] not in stops and entry[1][-1] > 0][-MAX_BLEND_WEEKS:] or [even]
    mean = [sum(at) / len(free) for at in zip(*free)]   # statistics.mean took most of the forecast's time here
    continued: List[Tuple] = []
    for entry in levels:
        stop = stops.get(entry[0])
        if stop is None:
            continued.append(entry)
            continue
        own = entry[1]
        # `blend(own[stop], free, stop, target_h=h)` for every later hour: only the rest changes with h, the
        # pace does not. One `blend` call per hour took 70 ms per forecast with ten stopped weeks.
        pace = pace_so_far(own[stop], mean[stop], mean[-1])
        tail = [own[stop] + max(0.0, mean[h] - mean[stop]) * pace for h in range(stop + 1, WEEK_HOURS + 1)]
        continued.append((entry[0], own[:stop + 1] + tail) + tuple(entry[2:]))
    return continued


class KnownPast:
    """Measured weeks with running calibration: what is known before week i starts (no look-ahead)."""

    def __init__(self, measured: Sequence[WeekHistory], log_hours: Optional[Dict[str, object]]) -> None:
        self.measured = list(measured)
        self.log_hours = log_hours
        self._k = running_k(self.measured, log_hours)   # one more entry: for a week after all of them
        self._cache: Dict[Tuple[int, int], List[List[float]]] = {}

    def k_now(self, current: Optional[Tuple[int, Sequence[float], float]] = None) -> Optional[float]:
        """Percent of the limit per unit of session-log activity, or None without a basis.

        Taken from the measured hours of finished weeks: each window on its own, so the jump at a reset
        never counts, while a dip and its recovery cancel out. A late-started week counts from its first
        measurement on. Only without such a week the current week calibrates (`current` is its window
        start, hourly series and elapsed hours); that start-up value moves with every new hour, a
        measured past does not.
        """
        k = self._k[-1]
        return k if k is not None else cold_start_k(self.log_hours, current)

    def levels(self, i: int, start: int, hours: Optional[Sequence[float]], at_h: int) -> List[List[float]]:
        """Heights of the weeks before week i, seen at hour `at_h` of it (`hours`: its own measurements so far)."""
        k = self._k[i]
        key = (i, -1 if k is not None else at_h)
        if key not in self._cache:
            if k is None and hours is not None:
                k = cold_start_k(self.log_hours, (start, hours, float(at_h)))
            self._cache[key] = recent_levels(week_levels(self.measured[:i], self.log_hours, k, start))
        return self._cache[key]


def miss(point: float, actual: float, stopped: bool = False) -> float:
    """Forecast error in points. An actual at the limit is only a lower bound: any forecast beyond it is a hit.

    `stopped` says the same of an actual below the limit: in the normal tariff, a week in which usage counted
    more than normal stopped under 100.
    """
    if stopped or actual >= OVER_THRESHOLD:
        actual = min(actual, OVER_THRESHOLD)
        point = min(point, actual)
    return abs(point - actual)


def open_at(week: WeekHistory, h: int) -> bool:
    """Whether a forecast made at hour `h` still had something to foresee.

    Forecasts from an hour at the limit always hit and would flatter the accuracy that allows upgrades.
    """
    return week.hourly[h] < OVER_THRESHOLD and (week.stop_idx is None or h < week.stop_idx)


def _backtest_errors(known: KnownPast) -> List[float]:
    """Absolute errors of the mid-week blend against each week's measured end, newest week last.

    A week is checked only at an hour it measured, with `k` and the heights of the weeks before it
    (running sums, no look-ahead, no checking a week against itself except at a cold start).
    """
    errors: List[float] = []
    mid = WEEK_HOURS // 2
    for i, week in enumerate(known.measured):
        if (i >= MIN_WEEKS_STAGE2 and week.measured_at(mid) and open_at(week, mid) and week.hourly[mid] > 0
                and week.end_value > 0):
            start = week.resets_at - WEEK_HOURS * 3600
            point = blend(week.hourly[mid], known.levels(i, start, week.hourly, mid), mid)
            if point is not None:
                errors.append(miss(point, week.end_value, week.stop_idx is not None))
    return errors


def _backtest(known: KnownPast) -> Optional[float]:
    """Mean absolute error of mid-week forecasts against actual week ends."""
    errors = _backtest_errors(known)
    return statistics.mean(errors) if len(errors) >= MIN_BACKTEST_ERRORS else None


# Weights for the blended weekly rhythm (in "weeks of evidence").
PRIOR_WEIGHT = 1.0       # even pace, so a forecast without data is linear
LOG_WEEK_WEIGHT = 0.5    # a week reconstructed from Claude Code session logs
CONFIDENCE_HALF = 2.0    # evidence at which confidence reaches 50 %
MAX_LOG_WEEKS = 8


def _log_week_curve(log_hours: Dict[str, object], start: int) -> Optional[List[float]]:
    """Cumulative share curve of the window starting at `start` from session-log activity, or None."""
    first_hour = int(log_hours.get("start_hour", 0))
    values: Sequence[float] = log_hours.get("values") or []  # type: ignore[assignment]
    offset = start // 3600 - first_hour
    if offset < 0 or offset + WEEK_HOURS > len(values):
        return None
    cumulative = cumulative_activity(values, offset)
    total = cumulative[-1]
    if total <= 0:
        return None
    return [c / total for c in cumulative]


def log_week_shares(log_hours: Optional[Dict[str, object]], window_start: int,
                    skip_resets: Sequence[int] = ()) -> List[List[float]]:
    """Cumulative share curves of past windows, rebuilt from hourly session-log activity."""
    if not log_hours:
        return []
    shares: List[List[float]] = []
    for k in range(1, MAX_LOG_WEEKS + 1):
        start = window_start - k * WEEK_HOURS * 3600
        if any(same_window(r, start + WEEK_HOURS * 3600) for r in skip_resets):
            continue
        curve = _log_week_curve(log_hours, start)
        if curve is not None:
            shares.append(curve)
    return shares


def blended_profile(weeks: Sequence[WeekHistory], log_hours: Optional[Dict[str, object]], window_start: int,
                    log_shares: Sequence[Sequence[float]]) -> Tuple[List[float], float]:
    """Weekly rhythm (cumulative share per hour 0..168) and the evidence behind it, in weeks.

    Each hour is the weighted mean over the curves that know that hour. A week that was only
    measured from some hour on contributes its measurement from there; before that, its own
    session-log curve if there is one, else nothing. Evidence counts the hours a curve knows.
    """
    n = WEEK_HOURS + 1
    entries: List[Tuple[Sequence[Optional[float]], float]] = [([h / WEEK_HOURS for h in range(n)], PRIOR_WEIGHT)]
    entries += [(curve, LOG_WEEK_WEIGHT) for curve in log_shares]
    for w in weeks:
        if w.end_value <= 0:
            continue
        entries.append(([v / w.end_value if h >= w.first_idx else None for h, v in enumerate(w.hourly)], 1.0))
        if w.first_idx > 0 and log_hours:
            curve = _log_week_curve(log_hours, w.resets_at - WEEK_HOURS * 3600)
            if curve is not None:
                entries.append(([v if h < w.first_idx else None for h, v in enumerate(curve)], LOG_WEEK_WEIGHT))
    profile: List[float] = []
    for h in range(n):
        known = [(curve[h], weight) for curve, weight in entries if curve[h] is not None]
        profile.append(sum(v * weight for v, weight in known) / sum(weight for _, weight in known))
    # Hours are averaged over different sets of weeks with different totals, so the mean can dip.
    # Cumulative usage never falls and every week ends at its own total, i.e. share 1.
    peak = 0.0
    for h in range(n):
        peak = max(peak, min(1.0, profile[h]))
        profile[h] = peak
    profile[-1] = 1.0
    evidence = sum(weight * sum(1 for v in curve if v is not None) / n for curve, weight in entries[1:])
    return profile, evidence


def _log_shape(log_hours: Optional[Dict[str, object]], window_start: int, hours: int) -> Optional[List[float]]:
    """Cumulative session-log activity for hours 0..hours of the current window, or None."""
    if not log_hours or hours < 1:
        return None
    first_hour = int(log_hours.get("start_hour", 0))
    values: Sequence[float] = log_hours.get("values") or []  # type: ignore[assignment]
    offset = window_start // 3600 - first_hour
    if offset < 0 or offset + hours > len(values):
        return None
    cumulative, curve = 0.0, [0.0]
    for v in values[offset:offset + hours]:
        cumulative += max(0.0, v)
        curve.append(cumulative)
    return curve if cumulative > 0 else None


MIN_CALIBRATION_USED = 5.0     # % used this week before log activity is converted to %
MIN_CALIBRATION_HOURS = 24


def log_values(log_hours: Optional[Dict[str, object]]) -> Tuple[int, Sequence[float]]:
    if not log_hours:
        return 0, []
    return int(log_hours.get("start_hour", 0)), (log_hours.get("values") or [])  # type: ignore[return-value]


def measured_gain(week: WeekHistory, first_hour: int, values: Sequence[float]) -> Tuple[float, float]:
    """(percent gained, log activity) over the measured hours of a finished week that the log covers."""
    offset = (week.resets_at - WEEK_HOURS * 3600) // 3600 - first_hour
    gained = activity = 0.0
    # Activity after the stop brought no percent, it would only lower `k`.
    for h in range(week.first_idx + 1, week.last_idx + 1):
        if 0 <= offset + h - 1 < len(values):
            gained += week.hourly[h] - week.hourly[h - 1]
            activity += values[offset + h - 1]
    return gained, activity


def cold_start_k(log_hours: Optional[Dict[str, object]], current: Optional[Tuple[int, Sequence[float], float]]
                  ) -> Optional[float]:
    if current is None or not log_hours:
        return None
    first_hour, values = log_values(log_hours)
    window_start, current_hourly, now_h = current
    offset = window_start // 3600 - first_hour
    covered_h = min(now_h, float(len(values) - offset))
    if offset < 0 or covered_h < MIN_CALIBRATION_HOURS or not current_hourly:
        return None
    used_then = _interp(current_hourly, covered_h)
    recent = sum(values[offset:offset + int(covered_h)])
    if used_then < MIN_CALIBRATION_USED or recent <= 0:
        return None
    return used_then / recent


def running_k(weeks: Sequence[WeekHistory], log_hours: Optional[Dict[str, object]]) -> List[Optional[float]]:
    """`k` known before each week starts (index i: from the weeks before i), and after all of them (last index).

    Percent gained over log activity on the measured hours; None while there is neither.
    """
    first_hour, values = log_values(log_hours)
    known: List[Optional[float]] = []
    gained = activity = 0.0
    for week in weeks:
        known.append(gained / activity if activity > 0 and gained > 0 else None)
        week_gain, week_activity = measured_gain(week, first_hour, values)
        gained += week_gain
        activity += week_activity
    known.append(gained / activity if activity > 0 and gained > 0 else None)
    return known


def cumulative_activity(values: Sequence[float], offset: int) -> List[float]:
    """Log activity of the week starting at `offset`, cumulative per hour 0..168."""
    cumulative, curve = 0.0, [0.0]
    for v in values[offset:offset + WEEK_HOURS]:
        cumulative += v
        curve.append(cumulative)
    return curve


def estimate_log_weeks(log_hours: Optional[Dict[str, object]], window_start: int, k: Optional[float],
                       skip_resets: Sequence[int]) -> List[Tuple[int, float]]:
    """Estimate end values of past weeks: their log activity times `k`.

    Covers Claude Code only (claude.ai and the desktop app are missing), so it is a rough start value.
    """
    if not log_hours or not k:
        return []
    first_hour, values = log_values(log_hours)
    estimates: List[Tuple[int, float]] = []
    for n in range(1, MAX_LOG_WEEKS + 1):
        start = window_start - n * WEEK_HOURS * 3600
        resets_at = start + WEEK_HOURS * 3600
        if any(same_window(r, resets_at) for r in skip_resets):
            continue
        week_offset = start // 3600 - first_hour
        if week_offset < 0 or week_offset + WEEK_HOURS > len(values):
            continue
        total = sum(values[week_offset:week_offset + WEEK_HOURS])
        if total > 0:
            estimates.append((resets_at, k * total))
    return sorted(estimates)


def week_levels(measured: Sequence[WeekHistory], log_hours: Optional[Dict[str, object]], k: Optional[float],
                start: int, even: Optional[Sequence[float]] = None) -> List[Tuple[int, List[float]]]:
    """Height in percent of every past week and hour (169 values, oldest week first)."""
    return [(entry[0], entry[1]) for entry in week_levels_sourced(measured, log_hours, k, start, even)]


def week_levels_sourced(measured: Sequence[WeekHistory], log_hours: Optional[Dict[str, object]],
                        k: Optional[float], start: int,
                        even: Optional[Sequence[float]] = None) -> List[Tuple[int, List[float], int, int]]:
    """`week_levels` with two more values per week: the first and the last hour index its height is measured.

    The first is 0 for a fully measured week, `first_idx` for a late-started one, `WEEK_HOURS + 1` for a week
    known only from the session logs; the last is the hour the limit stopped the week, else `WEEK_HOURS`.
    Hours outside are estimated.

    Measured hours keep their value. Hours before a late first measurement are scaled to it by the
    week's log activity, else by the learned rhythm. A week without measurement is its log activity
    times `k`; without `k` only measured weeks appear.

    A week the limit stopped goes on beyond the stop (`go_on_after_limit`). `even` stands in when no week
    was free of the limit, by default an even week that reaches 100 % at its end.
    """
    first_hour, values = log_values(log_hours)
    profile: Optional[List[float]] = None
    levels: List[Tuple[int, List[float], int, int]] = []
    for week in measured:
        hourly = list(week.hourly)
        if week.first_idx > 0:
            shape = _log_week_curve(log_hours, week.resets_at - WEEK_HOURS * 3600) if log_hours else None
            if shape is None or shape[week.first_idx] <= 0:
                if profile is None:
                    profile, _ = blended_profile(measured, log_hours, start, log_week_shares(
                        log_hours, start, [w.resets_at for w in measured]))
                shape = profile
            anchor = shape[week.first_idx]
            for h in range(week.first_idx):
                hourly[h] = week.hourly[week.first_idx] * shape[h] / anchor
        levels.append((week.resets_at, hourly, week.first_idx, week.last_idx))
    for resets_at, _ in estimate_log_weeks(log_hours, start, k, [w.resets_at for w in measured]):
        offset = (resets_at - WEEK_HOURS * 3600) // 3600 - first_hour
        estimated = [c * (k or 0.0) for c in cumulative_activity(values, offset)]
        levels.append((resets_at, estimated, WEEK_HOURS + 1, WEEK_HOURS))
    stops = {w.resets_at: w.stop_idx for w in measured if w.stop_idx is not None}
    if not stops:
        return sorted(levels)
    even = even or [OVER_THRESHOLD * h / WEEK_HOURS for h in range(WEEK_HOURS + 1)]
    return go_on_after_limit(sorted(levels), stops, even)


def _reconstruct_start(hourly: List[float], first_h: float, first_value: float,
                       log_hours: Optional[Dict[str, object]], window_start: int,
                       profile: Sequence[float]) -> None:
    """Fill the unobserved hours before the first sample, scaled to the first measured value.

    Uses this week's session-log activity when it covers the gap, else the learned profile.
    """
    shape = _log_shape(log_hours, window_start, int(math.ceil(first_h)))
    if shape is None or _interp(shape, first_h) <= 0:
        shape = list(profile)
    anchor = _interp(shape, first_h)
    for h in range(len(hourly)):
        if h >= first_h:
            break
        hourly[h] = first_value * (_interp(shape, h) / anchor if anchor > 0 else h / first_h)


def _pace_ratio(current_hourly: List[float], now_h: float, resets_at: int,
                log_hours: Optional[Dict[str, object]], periods: Sequence[metering.Period]) -> float:
    """Usage of the last 24 hours against the average of 24 hours of this week, in the normal tariff.

    Not capped at the limit: a pace says how much work was done, not what was left of the limit.
    """
    week = WeekHistory(resets_at, current_hourly)
    converted, _, _ = metering.in_tariff_of(0, [week], log_hours, periods, [1.0] * WEEK_HOURS)
    even = converted[0].hourly
    return (even[-1] - _interp(even, now_h - 24)) / (even[-1] / now_h * 24)


def forecast_week(window: Window, samples: Sequence[Sample], now: Optional[float] = None,
                  log_hours: Optional[Dict[str, object]] = None,
                  bench: Optional[Dict[str, object]] = None,
                  periods: Sequence[metering.Period] = (),
                  shown: Optional[Sequence[metering.Source]] = None) -> Forecast:
    """Forecast the weekly window from its current value and everything learned so far.

    The weekly rhythm is a weighted blend of an even-pace prior, weeks rebuilt from
    Claude Code session logs and fully observed weeks. Every new week shifts the blend
    a little, so the forecast improves continuously instead of switching modes.
    """
    current_time = now if now is not None else time.time()
    start = window.starts_at
    now_h = max(0.0, min(float(WEEK_HOURS), (current_time - start) / 3600))
    used = window.used_pct
    elapsed = window.elapsed_pct(current_time)

    current_samples = [s for s in samples if same_window(s[2], window.resets_at)]
    current_hourly = hourly_series(current_samples, start, int(math.floor(now_h)))
    if current_hourly:
        current_hourly[-1] = used
    past = [s for s in samples if s[2] < window.resets_at - RESET_TOLERANCE_SECONDS]
    reported, reported_log = measured_weeks(past, current_time), log_hours
    # Everything below reads the past in the tariff of the running week; only what is shown stays as reported.
    measured, log_hours, repriced = metering.in_tariff_of(start, reported, log_hours, periods)
    full_weeks = [w for w in measured if w.first_idx == 0]
    log_shares = log_week_shares(log_hours, start, [w.resets_at for w in measured])
    profile, evidence = blended_profile(measured, log_hours, start, log_shares)
    confidence = evidence / (evidence + CONFIDENCE_HALF)

    # Tracking may have started mid-week: estimate the unobserved start instead of drawing zeros.
    first_sample = min(current_samples, default=None)
    first_h = (first_sample[0] - start) / 3600 if first_sample else now_h
    first_value = first_sample[1] if first_sample else used
    reconstructed_until = 0.0
    # A first value near 0 means nothing was missed, even if it came hours after the reset.
    if first_h >= 1 and first_value >= 1.0 and current_hourly:
        _reconstruct_start(current_hourly, first_h, first_value, log_hours, start, profile)
        reconstructed_until = min(first_h, now_h)

    result = Forecast(window=window.name, used=used, elapsed=elapsed, status=STATUS_EARLY,
                      stage=1 if evidence == 0 else 2, point=used, weeks_of_history=len(full_weeks),
                      current_hourly=current_hourly, confidence=confidence, log_weeks=len(log_shares),
                      measured_days=round(sum(WEEK_HOURS - w.first_idx for w in measured) / 24, 1),
                      reconstructed_until=reconstructed_until,
                      reconstructed_value=first_value if reconstructed_until else 0.0,
                      past_weeks=[(w.resets_at, w.end_value) for w in reported][-8:])

    remaining_days = max((WEEK_HOURS - now_h) / 24, 1 / 24)
    result.daily_budget = max(0.0, (100.0 - used) / remaining_days)
    if now_h >= 1:
        result.pace_avg_24h = used / now_h * 24
    past_value = _interp(current_hourly, now_h - 24) if now_h >= 24 and current_hourly else 0.0
    result.pace_24h = used - past_value
    if now_h > 24 and used > 0:
        result.pace_ratio = _pace_ratio(current_hourly, now_h, window.resets_at, reported_log, periods)
    result.pace_24h_estimated = reconstructed_until > 0 and now_h - 24 < reconstructed_until
    known = KnownPast(measured, log_hours)
    result.k = known.k_now((start, current_hourly, now_h))
    result.tariff_now = metering.tariff_at(current_time, periods)
    result.repriced_weeks = repriced
    # `periods` joins what `shown` keeps apart; without `shown` they are all of the list.
    touching = metering.week_periods(start, current_time,
                                     metering.announced_sources(periods) if shown is None else shown)
    if touching or repriced:
        result.metering_state = {"factor": result.tariff_now, "repriced_weeks": repriced, "periods": touching}
    result.estimated_weeks = estimate_log_weeks(metering.as_reported(reported_log, periods), start, result.k,
                                                [w.resets_at for w in measured])

    grid = [now_h] + [float(h) for h in range(int(math.floor(now_h)) + 1, WEEK_HOURS + 1)]
    share_now = _interp(profile, now_h)
    result.target_now = 100.0 * share_now
    if evidence > 0:
        result.fair_curve = [(float(h), 100.0 * v) for h, v in enumerate(profile)]

    share_value = used / share_now if share_now >= MIN_SHARE and elapsed >= EARLY_ELAPSED_PCT else None
    sourced_levels = week_levels_sourced(measured, log_hours, result.k, start, metering.even_week(start, periods))
    past_levels = recent_levels(sourced_levels)
    point: Optional[float] = blend(used, past_levels, now_h)
    comparable = any(w[-1] > 0 for w in past_levels)
    if point is None and not comparable:
        point = share_value
    if point is not None:
        error = error_for_day(bench, now_h, point, metering.rest_rate(start, now_h, periods))
        low = lower_edge(used, point, error)
        high = upper_edge(point, share_value, error)
        remaining_share = max(1e-6, 1.0 - share_now)

        def scaled(target: float, h: float) -> float:
            return used + (target - used) * (_interp(profile, h) - share_now) / remaining_share

        result.curve = [(h, scaled(point, h)) for h in grid]
        result.band = [(h, scaled(low, h), scaled(high, h)) for h in grid]
        result.point, result.low, result.high = point, low, high
    else:
        rate = used / now_h if now_h > 0 else 0.0
        result.curve = [(h, used + rate * (h - now_h)) for h in grid]
        result.point = result.curve[-1][1]

    result.typical_now = typical_level(past_levels, now_h)
    result.typical_weeks = len(past_levels) if result.typical_now is not None else None
    result.typical_now_estimated = result.typical_now is not None and typical_estimated(sourced_levels, now_h)
    # The accuracy is measured in the normal tariff, so that it says the same whether or not a period ran.
    normal = KnownPast(metering.in_normal(reported, reported_log, periods), reported_log) if periods else known
    result.accuracy = _backtest(normal)
    if result.accuracy is not None:
        result.stage = 3

    # No blend value (nothing used yet, or no weeks to compare) and no share value to stand in: still early.
    result.status = STATUS_EARLY if point is None and used < OVER_THRESHOLD else status_for(used, result.point)
    result.factor = None if result.status == STATUS_EARLY else pace_factor(used, result.point)
    for h, value in result.curve:
        if value >= OVER_THRESHOLD and h > now_h:
            result.limit_at = int(start + h * 3600)
            break
    return result


def forecast_linear(window: Window, now: Optional[float] = None) -> Forecast:
    """Linear forecast, used for the short five-hour window."""
    current_time = now if now is not None else time.time()
    elapsed = window.elapsed_pct(current_time)
    point = window.used_pct / (elapsed / 100) if elapsed > 0 else window.used_pct
    early = window.used_pct < OVER_THRESHOLD and elapsed < EARLY_ELAPSED_PCT
    status = STATUS_EARLY if early else status_for(window.used_pct, point)
    result = Forecast(window=window.name, used=window.used_pct, elapsed=elapsed,
                      status=status, stage=1, point=point,
                      factor=None if early else pace_factor(window.used_pct, point), target_now=elapsed)
    if point > OVER_THRESHOLD and window.used_pct > 0 and elapsed > 0:
        seconds_to_limit = (OVER_THRESHOLD - window.used_pct) / (window.used_pct / (current_time - window.starts_at))
        result.limit_at = int(current_time + max(0.0, seconds_to_limit))
    return result


def rhythm_from_logs(log_hours: Optional[Dict[str, object]]) -> Optional[Dict[str, object]]:
    """Activity per local weekday and hour from session-log history (relative units)."""
    if not log_hours:
        return None
    first_hour = int(log_hours.get("start_hour", 0))
    values: Sequence[float] = log_hours.get("values") or []  # type: ignore[assignment]
    totals = [[0.0] * 24 for _ in range(7)]
    days = set()
    for i, value in enumerate(values):
        if value <= 0:
            continue
        local = time.localtime((first_hour + i) * 3600)
        totals[local.tm_wday][local.tm_hour] += value
        days.add((local.tm_year, local.tm_yday))
    if not days:
        return None
    return {"matrix": totals, "days": len(days), "source": "logs"}


def rhythm(samples: Sequence[Sample], now: Optional[float] = None,
           periods: Sequence[metering.Period] = ()) -> Optional[Dict[str, object]]:
    """Average usage increase per local weekday (Mon=0) and hour, from weekly samples, in the normal tariff."""
    current_time = now if now is not None else time.time()
    totals = [[0.0] * 24 for _ in range(7)]
    ordered = sorted(samples, key=lambda s: (s[2], s[0]))
    days_seen = set()
    previous: Optional[Sample] = None
    for sample in ordered:
        local = time.localtime(sample[0])
        days_seen.add((local.tm_year, local.tm_yday))
        if previous and same_window(previous[2], sample[2]):
            delta = sample[1] - previous[1]
        else:
            delta = sample[1]  # first sample of a window: usage since reset
        if delta > 0:
            # The gain happened before its reading: a reading on the hour belongs to the hour that just ended.
            totals[local.tm_wday][local.tm_hour] += delta / metering.tariff_at(sample[0] - 1, periods)
        previous = sample
    if not days_seen:
        return None
    first = min(s[0] for s in samples)
    weeks = max(1.0, (current_time - first) / (WEEK_HOURS * 3600))
    return {"matrix": [[v / weeks for v in row] for row in totals], "days": len(days_seen)}
