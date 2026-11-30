"""Forecasts for the current snapshot, shared by the app outputs and the budget core."""

from __future__ import annotations

from typing import Optional, Tuple

from . import paths
from .forecast import Forecast, forecast_linear, forecast_week, rhythm, rhythm_from_logs
from .jsonio import read_json
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot
from .store import Store

HISTORY_DAYS = 70


def store() -> Store:
    return Store(paths.database_file())


def build_forecasts(snapshot: Snapshot, now: float) -> Tuple[Optional[Forecast], Optional[Forecast], Optional[dict]]:
    active = snapshot.active_windows(now)
    history = store().samples(SEVEN_DAY, since=int(now - HISTORY_DAYS * 86400))
    log_hours = read_json(paths.session_history_file())
    log_hours = log_hours if isinstance(log_hours, dict) else None
    week = forecast_week(active[SEVEN_DAY], history, now, log_hours) if SEVEN_DAY in active else None
    five = forecast_linear(active[FIVE_HOUR], now) if FIVE_HOUR in active else None
    own_rhythm = rhythm(history, now) if history else None
    if (own_rhythm is None or int(own_rhythm["days"]) < 14) and log_hours:
        own_rhythm = rhythm_from_logs(log_hours) or own_rhythm
    return week, five, own_rhythm
