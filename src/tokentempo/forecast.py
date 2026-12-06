"""Trend status and forecasts for rate limit windows.

The weekly rhythm is learned continuously: an even-pace prior blended with weeks
rebuilt from Claude Code session logs (cold start) and measured weeks. A
confidence value (0..1) and the band width follow the amount of evidence. Wherever a
week is measured it counts, however late tracking started: for the typical value, the
band and the backtested accuracy figure alike.
"""

from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .model import Window
from .store import RESET_TOLERANCE_SECONDS, Sample

# Direction status, derived from factor = sustainable rate / expected rate.
STATUS_EARLY = "early"      # too early in the window for a forecast
STATUS_ROOM = "room"        # factor >= 1.25: room to spare
STATUS_ON_PACE = "onpace"   # 1 <= factor < 1.25: on pace
STATUS_EASE = "ease"        # factor < 1: limit would be reached before the reset
STATUS_LIMITED = "limited"  # limit reached

ROOM_FACTOR = 1.25
OVER_THRESHOLD = 100.0
EARLY_ELAPSED_PCT = 10.0

WEEK_HOURS = 168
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


def status_for(elapsed_pct: float, used: float, forecast_pct: float) -> str:
    if used >= OVER_THRESHOLD:
        return STATUS_LIMITED
    if elapsed_pct < EARLY_ELAPSED_PCT:
        return STATUS_EARLY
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

    @property
    def end_value(self) -> float:
        return self.hourly[-1]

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
    factor: float = math.inf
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
    typical_now: Optional[float] = None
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


def _same_window(resets_a: int, resets_b: int) -> bool:
    return abs(resets_a - resets_b) <= RESET_TOLERANCE_SECONDS


def _finished_groups(samples: Sequence[Sample], now: float) -> List[List[Sample]]:
    groups: List[List[Sample]] = []
    for sample in sorted(samples, key=lambda s: (s[2], s[0])):
        if groups and _same_window(groups[-1][-1][2], sample[2]):
            groups[-1].append(sample)
        else:
            groups.append([sample])
    return [g for g in groups if max(s[2] for s in g) <= now]


def _observed_late(group: Sequence[Sample]) -> bool:
    start = max(s[2] for s in group) - WEEK_HOURS * 3600
    first = min(group)
    return (first[0] - start) / 3600 > MAX_FIRST_SAMPLE_DELAY_HOURS and first[1] > MAX_FIRST_SAMPLE_USED_PCT


def measured_weeks(samples: Sequence[Sample], now: float) -> List[WeekHistory]:
    """Every finished window with at least one sample (oldest first).

    The last sample is its end value, however long before the reset it was taken: samples are
    stored only on change, so a gap after the last one means no change was seen.
    """
    weeks: List[WeekHistory] = []
    for group in _finished_groups(samples, now):
        resets_at = max(s[2] for s in group)
        start = resets_at - WEEK_HOURS * 3600
        hourly = hourly_series(group, start, WEEK_HOURS)
        hourly[-1] = max(group)[1]
        first_idx = 0
        if _observed_late(group):
            first_idx = min(WEEK_HOURS, max(0, int(math.ceil((min(group)[0] - start) / 3600))))
        weeks.append(WeekHistory(resets_at, hourly, first_idx))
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


def _quantile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lower = int(math.floor(pos))
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (pos - lower)


MIN_BACKTEST_ERRORS = 3


def _backtest(weeks: Sequence[WeekHistory]) -> Optional[float]:
    """Mean absolute error of mid-week forecasts against actual week ends.

    A week is checked only at an hour it measured, against its measured end, with the profile
    of the weeks before it (no look-ahead, no checking a week against itself).
    """
    errors = []
    mid = WEEK_HOURS // 2
    for i in range(MIN_WEEKS_STAGE2, len(weeks)):
        week = weeks[i]
        if not week.measured_at(mid) or week.hourly[mid] <= 0 or week.end_value <= 0:
            continue
        profile, _ = blended_profile(weeks[:i], None, 0, [])
        if profile[mid] <= 0.05:
            continue
        errors.append(abs(week.hourly[mid] / profile[mid] - week.end_value))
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
    week = values[offset:offset + WEEK_HOURS]
    total = sum(week)
    if total <= 0:
        return None
    cumulative, curve = 0.0, [0.0]
    for v in week:
        cumulative += v
        curve.append(cumulative / total)
    return curve


def log_week_shares(log_hours: Optional[Dict[str, object]], window_start: int,
                    skip_resets: Sequence[int] = ()) -> List[List[float]]:
    """Cumulative share curves of past windows, rebuilt from hourly session-log activity."""
    if not log_hours:
        return []
    shares: List[List[float]] = []
    for k in range(1, MAX_LOG_WEEKS + 1):
        start = window_start - k * WEEK_HOURS * 3600
        if any(_same_window(r, start + WEEK_HOURS * 3600) for r in skip_resets):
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


def estimate_log_weeks(log_hours: Optional[Dict[str, object]], window_start: int, current_hourly: Sequence[float],
                       now_h: float, skip_resets: Sequence[int]) -> List[Tuple[int, float]]:
    """Estimate end values of past weeks: this week's % per unit of log activity times their activity.

    Covers Claude Code only (claude.ai and the desktop app are missing), so it is a rough start value.
    """
    if not log_hours or not current_hourly:
        return []
    first_hour = int(log_hours.get("start_hour", 0))
    values: Sequence[float] = log_hours.get("values") or []  # type: ignore[assignment]
    offset = window_start // 3600 - first_hour
    covered_h = min(now_h, float(len(values) - offset))
    if offset < 0 or covered_h < MIN_CALIBRATION_HOURS:
        return []
    used_then = _interp(current_hourly, covered_h)
    activity = sum(values[offset:offset + int(covered_h)])
    if used_then < MIN_CALIBRATION_USED or activity <= 0:
        return []
    per_unit = used_then / activity
    estimates: List[Tuple[int, float]] = []
    for k in range(1, MAX_LOG_WEEKS + 1):
        start = window_start - k * WEEK_HOURS * 3600
        resets_at = start + WEEK_HOURS * 3600
        if any(_same_window(r, resets_at) for r in skip_resets):
            continue
        week_offset = start // 3600 - first_hour
        if week_offset < 0 or week_offset + WEEK_HOURS > len(values):
            continue
        total = sum(values[week_offset:week_offset + WEEK_HOURS])
        if total > 0:
            estimates.append((resets_at, per_unit * total))
    return sorted(estimates)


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


def forecast_week(window: Window, samples: Sequence[Sample], now: Optional[float] = None,
                  log_hours: Optional[Dict[str, object]] = None) -> Forecast:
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

    current_samples = [s for s in samples if _same_window(s[2], window.resets_at)]
    current_hourly = hourly_series(current_samples, start, int(math.floor(now_h)))
    if current_hourly:
        current_hourly[-1] = used
    past = [s for s in samples if s[2] < window.resets_at - RESET_TOLERANCE_SECONDS]
    measured = measured_weeks(past, current_time)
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
                      past_weeks=[(w.resets_at, w.end_value) for w in measured][-8:])

    remaining_days = max((WEEK_HOURS - now_h) / 24, 1 / 24)
    result.daily_budget = max(0.0, (100.0 - used) / remaining_days)
    if now_h >= 1:
        result.pace_avg_24h = used / now_h * 24
    past_value = _interp(current_hourly, now_h - 24) if now_h >= 24 and current_hourly else 0.0
    result.pace_24h = used - past_value
    result.pace_24h_estimated = reconstructed_until > 0 and now_h - 24 < reconstructed_until
    result.estimated_weeks = estimate_log_weeks(log_hours, start, current_hourly, now_h,
                                                [w.resets_at for w in measured_weeks(samples, current_time)])

    grid = [now_h] + [float(h) for h in range(int(math.floor(now_h)) + 1, WEEK_HOURS + 1)]
    share_now = _interp(profile, now_h)
    result.target_now = 100.0 * share_now
    if evidence > 0:
        result.fair_curve = [(float(h), 100.0 * v) for h, v in enumerate(profile)]

    # Every past week with a measured end that also measured this hour speaks for "now".
    at_now = [w for w in measured if w.end_value > 0 and w.measured_at(now_h)]
    if share_now >= 0.03 and elapsed >= EARLY_ELAPSED_PCT:
        point = used / share_now
        ratios = [w.end_value / _interp(w.hourly, now_h) for w in at_now if _interp(w.hourly, now_h) >= 1]
        if len(ratios) >= 3:
            low, high = used * _quantile(ratios, 0.2), used * _quantile(ratios, 0.8)
        else:
            low = high = point
        # Rule of thumb, not measured: it only keeps the band from looking more certain than the data
        # allows, so it is wide while little is learned and never narrower than 2 points.
        half_width = 2.0 + max(0.0, point - used) * (0.08 + 0.4 * (1 - confidence))
        low, high = min(low, point - half_width), max(high, point + half_width)
        low = max(low, used)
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

    if at_now:
        result.typical_now = share_now * statistics.mean(w.end_value for w in at_now)
    result.accuracy = _backtest(measured)
    if result.accuracy is not None:
        result.stage = 3

    result.factor = pace_factor(used, result.point)
    result.status = status_for(elapsed, used, result.point)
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
    result = Forecast(window=window.name, used=window.used_pct, elapsed=elapsed,
                      status=status_for(elapsed, window.used_pct, point), stage=1, point=point,
                      factor=pace_factor(window.used_pct, point), target_now=elapsed)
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


def rhythm(samples: Sequence[Sample], now: Optional[float] = None) -> Optional[Dict[str, object]]:
    """Average usage increase per local weekday (Mon=0) and hour, from weekly samples."""
    current_time = now if now is not None else time.time()
    totals = [[0.0] * 24 for _ in range(7)]
    ordered = sorted(samples, key=lambda s: (s[2], s[0]))
    days_seen = set()
    previous: Optional[Sample] = None
    for sample in ordered:
        local = time.localtime(sample[0])
        days_seen.add((local.tm_year, local.tm_yday))
        if previous and _same_window(previous[2], sample[2]):
            delta = sample[1] - previous[1]
        else:
            delta = sample[1]  # first sample of a window: usage since reset
        if delta > 0:
            totals[local.tm_wday][local.tm_hour] += delta
        previous = sample
    if not days_seen:
        return None
    first = min(s[0] for s in samples)
    weeks = max(1.0, (current_time - first) / (7 * 86400))
    return {"matrix": [[v / weeks for v in row] for row in totals], "days": len(days_seen)}
