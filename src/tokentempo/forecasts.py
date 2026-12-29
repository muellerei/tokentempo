"""Forecasts for the current snapshot, shared by the app outputs and the budget core."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from . import metering, paths
from .forecast import Forecast, forecast_linear, forecast_week, rhythm, rhythm_from_logs
from .jsonio import read_json
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot
from .benchmark import BENCH_VERSION
from .store import Store

HISTORY_DAYS = 70
BENCH_MAX_AGE_SECONDS = 2 * 86400


def store() -> Store:
    return Store(paths.database_file())


def rhythm_inputs(now: float) -> Tuple[List[Tuple[int, float, int]], Optional[dict]]:
    """Weekly samples of the last HISTORY_DAYS and the cold start history from the session logs."""
    history = store().samples(SEVEN_DAY, since=int(now - HISTORY_DAYS * 86400))
    log_hours = read_json(paths.session_history_file())
    return history, log_hours if isinstance(log_hours, dict) else None


def read_bench(now: float) -> Optional[Dict[str, object]]:
    """The daily bench result, or None when it is missing, unreadable, of another version or older than 48 hours."""
    data = read_json(paths.benchmark_file())
    if not isinstance(data, dict) or data.get("bench_version") != BENCH_VERSION:
        return None
    generated_at = data.get("generated_at")
    if isinstance(generated_at, bool) or not isinstance(generated_at, (int, float)):
        return None
    if now - generated_at > BENCH_MAX_AGE_SECONDS:
        return None
    return data


def _choose_rhythm(history: List[Tuple[int, float, int]], log_hours: Optional[dict], now: float,
                   periods: Sequence[metering.Period] = ()) -> Optional[dict]:
    """Own measured rhythm once it covers 14 days, before that the estimate from the session logs.

    The estimate carries `own_days`, the calendar days of own measurement so far (0 without any).
    """
    own_rhythm = rhythm(history, now, periods) if history else None
    if (own_rhythm is None or int(own_rhythm["days"]) < 14) and log_hours:
        own_days = int(own_rhythm["days"]) if own_rhythm else 0
        from_logs = rhythm_from_logs(log_hours)
        if from_logs:
            return {**from_logs, "own_days": own_days}
    return own_rhythm


def current_rhythm(now: float) -> Optional[dict]:
    """Weekly rhythm (heatmap data) without needing a snapshot."""
    history, log_hours = rhythm_inputs(now)
    return _choose_rhythm(history, log_hours, now, metering.ANNOUNCED)


def build_forecasts(snapshot: Snapshot, now: float) -> Tuple[Optional[Forecast], Optional[Forecast], Optional[dict]]:
    active = snapshot.active_windows(now)
    history, log_hours = rhythm_inputs(now)
    week = (forecast_week(active[SEVEN_DAY], history, now, log_hours, read_bench(now), metering.ANNOUNCED)
            if SEVEN_DAY in active else None)
    five = forecast_linear(active[FIVE_HOUR], now) if FIVE_HOUR in active else None
    return week, five, _choose_rhythm(history, log_hours, now, metering.ANNOUNCED)
