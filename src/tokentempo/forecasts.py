"""Forecasts for the current snapshot, shared by the app outputs and the budget core."""

from __future__ import annotations

import sqlite3
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from . import changes, metering, ownentries, paths
from .config import Config, load_config
from .forecast import HISTORY_DAYS, Forecast, forecast_linear, forecast_week, rhythm, rhythm_from_logs
from .jsonio import read_json, safe_text
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot
from .benchmark import BENCH_VERSION, listed
from .store import Store

BENCH_MAX_AGE_SECONDS = 2 * 86400
# The statusline and `json` have someone waiting for them: give up on a lock sooner than the collector does.
DISPLAY_WAIT_SECONDS = 1


def store(wait: float = 5) -> Store:
    return Store(paths.database_file(), wait)


def _log_hours() -> Optional[dict]:
    log_hours = read_json(paths.session_history_file())
    return log_hours if isinstance(log_hours, dict) else None


def rhythm_inputs(now: float, wait: float = 5) -> Tuple[List[Tuple[int, float, int]], Optional[dict]]:
    """Weekly samples of the last HISTORY_DAYS and the cold start history from the session logs.

    Raises `sqlite3.Error`: the bench must not be computed as if there were no samples.
    """
    history = store(wait).samples(SEVEN_DAY, since=int(now - HISTORY_DAYS * 86400))
    return history, _log_hours()


def _display_inputs(now: float) -> Tuple[List[Tuple[int, float, int]], Optional[dict]]:
    """`rhythm_inputs` for what is shown: a history that cannot be read leaves the session logs to forecast from."""
    try:
        return rhythm_inputs(now, DISPLAY_WAIT_SECONDS)
    except sqlite3.Error as exc:
        print(f"tokentempo: could not read the history: {safe_text(exc)}", file=sys.stderr)
        return [], _log_hours()


def read_bench(now: float, periods: Sequence[metering.Period] = ()) -> Optional[Dict[str, object]]:
    """The daily bench result, or None when it is missing, unreadable, of another version, older than 48 hours
    or computed with other periods."""
    data = read_json(paths.benchmark_file())
    if not isinstance(data, dict) or data.get("bench_version") != BENCH_VERSION:
        return None
    if data.get("periods", []) != listed(periods):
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


def _periods(config: Optional[Config], saved: object, now: float) -> metering.Periods:
    """`effective_periods` from the series file as already loaded."""
    config = config or load_config()
    announced = metering.ANNOUNCED if config.announced_periods else ()
    found = []
    for entry in changes.read_detected(saved) if config.detected_periods else []:
        factor = round(entry["factor"], 2)  # type: ignore[call-overload]
        # A running one may still be something else, and converting dearer ones made the forecast worse.
        if not entry["running"] and factor < 1:
            found.append(metering.Period(int(entry["start"] // 3600) * 3600,  # type: ignore[operator]
                                         -int(-entry["end"] // 3600) * 3600, factor))  # type: ignore[operator]
    own = ownentries.load() or []  # a damaged file counts for nothing; `doctor` says so
    return metering.combined(announced, found, ownentries.own_periods(own), ownentries.lasting(own), now)


def effective_periods(config: Optional[Config], now: float) -> metering.Periods:
    """The periods that count, the one place that puts them together.

    The announced list and the finished detected periods in which a percent brought more, which the settings
    switch off, and the user's own entries.
    """
    return _periods(config, read_json(paths.session_history_file()), now)


def current_rhythm(now: float, config: Optional[Config] = None) -> Optional[dict]:
    """Weekly rhythm (heatmap data) without needing a snapshot."""
    history, log_hours = _display_inputs(now)
    return _choose_rhythm(history, log_hours, now, _periods(config, log_hours, now).converting)


def build_forecasts(snapshot: Snapshot, now: float, config: Optional[Config] = None
                    ) -> Tuple[Optional[Forecast], Optional[Forecast], Optional[dict]]:
    active = snapshot.active_windows(now)
    history, log_hours = _display_inputs(now)
    # From the read above, not a second one: this is the statusline's path. current_percent_change still reads
    # the file again.
    both = _periods(config, log_hours, now)
    periods = both.converting
    week = None
    if SEVEN_DAY in active:
        window = active[SEVEN_DAY]
        week = forecast_week(window, history, now, log_hours, read_bench(now, periods), periods, both.shown)
        week.metering_state = metering.with_own(week.metering_state, week.tariff_now, both, window.starts_at, now,
                                                now - HISTORY_DAYS * 86400)
    five = forecast_linear(active[FIVE_HOUR], now) if FIVE_HOUR in active else None
    return week, five, _choose_rhythm(history, log_hours, now, periods)
