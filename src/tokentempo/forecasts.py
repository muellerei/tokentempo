"""Forecasts for the current snapshot, shared by the app outputs and the budget core."""

from __future__ import annotations

from typing import List, Optional, Tuple

from . import paths
from .forecast import Forecast, forecast_linear, forecast_week, rhythm, rhythm_from_logs
from .jsonio import read_json
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot
from .store import Store

HISTORY_DAYS = 70


def store() -> Store:
    return Store(paths.database_file())


def _rhythm_inputs(now: float) -> Tuple[List[Tuple[int, float, int]], Optional[dict]]:
    """Weekly samples of the last HISTORY_DAYS and the cold start history from the session logs."""
    history = store().samples(SEVEN_DAY, since=int(now - HISTORY_DAYS * 86400))
    log_hours = read_json(paths.session_history_file())
    return history, log_hours if isinstance(log_hours, dict) else None


def _choose_rhythm(history: List[Tuple[int, float, int]], log_hours: Optional[dict], now: float) -> Optional[dict]:
    """Own measured rhythm once it covers 14 days, before that the estimate from the session logs."""
    own_rhythm = rhythm(history, now) if history else None
    if (own_rhythm is None or int(own_rhythm["days"]) < 14) and log_hours:
        own_rhythm = rhythm_from_logs(log_hours) or own_rhythm
    return own_rhythm


def current_rhythm(now: float) -> Optional[dict]:
    """Weekly rhythm (heatmap data) without needing a snapshot."""
    history, log_hours = _rhythm_inputs(now)
    return _choose_rhythm(history, log_hours, now)


def build_forecasts(snapshot: Snapshot, now: float) -> Tuple[Optional[Forecast], Optional[Forecast], Optional[dict]]:
    active = snapshot.active_windows(now)
    history, log_hours = _rhythm_inputs(now)
    week = forecast_week(active[SEVEN_DAY], history, now, log_hours) if SEVEN_DAY in active else None
    five = forecast_linear(active[FIVE_HOUR], now) if FIVE_HOUR in active else None
    return week, five, _choose_rhythm(history, log_hours, now)
