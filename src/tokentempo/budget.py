"""Budget state for agents (budget.json).

Turns the current forecasts into a small, stable contract that hooks, agent rules and the MCP server
read: the tightness ("level") per window with hysteresis, the tightest window, and two decision flags.
The schema is documented in docs/cli.md; changing it means bumping SCHEMA_VERSION.
"""

from __future__ import annotations

import math
import statistics
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import locking, paths, usagehours
from .config import Config
from .forecast import (STATUS_EARLY, STATUS_EASE, STATUS_LIMITED, STATUS_ON_PACE, STATUS_ROOM, ROOM_FACTOR,
                       WEEK_HOURS, Forecast, estimate_log_weeks, pace_factor)
from .forecasts import build_forecasts
from .jsonio import read_json, write_json_atomic
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot
from .store import RESET_TOLERANCE_SECONDS

SCHEMA_VERSION = 2
WRITE_INTERVAL_SECONDS = 300
FACTOR_MARGIN = 0.05
HINT_PCT = 90.0
HINT_MARGIN = 2.0
FIVE_HOUR_MIN_ELAPSED_PCT = 20.0  # the linear 5-hour forecast swings too much before this

UNKNOWN: Dict[str, Any] = {"version": SCHEMA_VERSION, "status": "unknown"}

# Statusline warning, highest priority first; an unknown budget only shows after an hour.
WARN_LIMITED, WARN_TIGHT_BRAKE, WARN_TIGHT, WARN_UNKNOWN = "limited", "tight_brake", "tight", "unknown"
UNKNOWN_VISIBLE_SECONDS = 3600

# Ordered tightness levels with the factor boundary to the next level up.
_LEVELS = (STATUS_EASE, STATUS_ON_PACE, STATUS_ROOM)
_UPPER_BOUNDARY = {STATUS_EASE: 1.0, STATUS_ON_PACE: ROOM_FACTOR}
_WINDOW_KEYS = {SEVEN_DAY: "week", FIVE_HOUR: "five"}


def _unknown(observed_at: Any = None) -> Dict[str, Any]:
    result = dict(UNKNOWN)
    if observed_at is not None:
        result["observed_at"] = observed_at
    return result


def _finite(value: Optional[float]) -> Optional[float]:
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def _level(forecast: Forecast, previous: Optional[str]) -> str:
    """Status of the forecast, but a level only changes once the factor is clearly past the boundary."""
    if forecast.status not in _LEVELS or previous not in _LEVELS:
        return forecast.status
    factor = forecast.factor
    level = _LEVELS.index(previous)
    while True:
        upper = _UPPER_BOUNDARY.get(_LEVELS[level])
        lower = _UPPER_BOUNDARY.get(_LEVELS[level - 1]) if level > 0 else None
        if upper is not None and factor >= upper + FACTOR_MARGIN:
            level += 1
        elif lower is not None and factor < lower - FACTOR_MARGIN:
            level -= 1
        else:
            return _LEVELS[level]


def _hint(forecast: Forecast, previous: Optional[bool]) -> bool:
    threshold = HINT_PCT - HINT_MARGIN if previous else HINT_PCT
    return forecast.point >= threshold


def _previous_window(previous: Optional[Dict[str, Any]], key: str, reset_at: int, now: float,
                     config: Config) -> Optional[Dict[str, Any]]:
    """The previous entry of a window, only if it belongs to the same window and is recent enough."""
    if not previous or previous.get("status") != "ok":
        return None
    if now - float(previous.get("observed_at") or 0) > config.stale_after_minutes * 60:
        return None
    entry = (previous.get("windows") or {}).get(key)
    if not isinstance(entry, dict) or not isinstance(entry.get("reset_at"), int):
        return None
    # Sources report the same reset with small differences; only a real new window resets the hysteresis.
    if abs(entry["reset_at"] - reset_at) > RESET_TOLERANCE_SECONDS:
        return None
    return entry


def _limit_at(forecast: Forecast, reset_at: int) -> Optional[int]:
    """Expected time the limit is reached (estimate), only when that happens before the reset (not once reached)."""
    limit_at = forecast.limit_at
    if forecast.status in (STATUS_EARLY, STATUS_LIMITED) or limit_at is None or limit_at > reset_at:
        return None
    return limit_at


def _window_entry(forecast: Forecast, reset_at: int, previous: Optional[Dict[str, Any]],
                  change: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    factor = _finite(forecast.factor)
    return {
        "used_pct": round(forecast.used, 1),
        "forecast_pct": round(forecast.point, 1),
        "factor": round(factor, 3) if factor is not None else None,
        "level": _level(forecast, previous.get("level") if previous else None),
        "hint": _hint(forecast, previous.get("hint") if previous else None),
        "reset_at": reset_at,
        "elapsed_pct": round(forecast.elapsed, 1),
        "confidence": round(forecast.confidence, 2),
        "accuracy": _finite(forecast.accuracy),
        "limit_at": _limit_at(forecast, reset_at),
        "metering": forecast.metering_state,
        "percent_change": change,
    }


def _counts_for_tightest(key: str, entry: Dict[str, Any]) -> bool:
    if entry["level"] == STATUS_EARLY:
        return False
    return key != "five" or entry["elapsed_pct"] >= FIVE_HOUR_MIN_ELAPSED_PCT


def _tightness(entry: Dict[str, Any]) -> float:
    if entry["level"] == STATUS_LIMITED:
        return -1.0
    return entry["factor"] if entry["factor"] is not None else math.inf


def compute_budget(snapshot: Optional[Snapshot], week: Optional[Forecast], five: Optional[Forecast],
                   previous: Optional[Dict[str, Any]], config: Config, now: float,
                   percent_change: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Budget state for the given forecasts (pure, no I/O)."""
    if snapshot is None:
        return _unknown()
    if week is None or SEVEN_DAY not in snapshot.windows or now - snapshot.observed_at > config.stale_after_minutes * 60:
        return _unknown(snapshot.observed_at)

    windows: Dict[str, Optional[Dict[str, Any]]] = {"week": None, "five": None}
    for name, forecast in ((SEVEN_DAY, week), (FIVE_HOUR, five)):
        if forecast is None or name not in snapshot.windows:
            continue
        key = _WINDOW_KEYS[name]
        reset_at = snapshot.windows[name].resets_at
        windows[key] = _window_entry(forecast, reset_at, _previous_window(previous, key, reset_at, now, config),
                                     percent_change if key == "week" else None)

    candidates = {k: e for k, e in windows.items() if e is not None and _counts_for_tightest(k, e)}
    tightest = min(candidates, key=lambda k: _tightness(candidates[k])) if candidates else None

    week_entry = windows["week"]
    decision_allowed = week_entry["level"] != STATUS_EARLY and week_entry["confidence"] >= config.agent_min_confidence
    upgrade_allowed = (decision_allowed and week_entry["level"] == STATUS_ROOM
                       and week_entry["accuracy"] is not None
                       and week_entry["accuracy"] <= config.agent_max_accuracy_error)
    return {
        "version": SCHEMA_VERSION,
        "observed_at": snapshot.observed_at,
        "status": "ok",
        "plan": snapshot.plan,
        "tightest": tightest,
        "decision_allowed": decision_allowed,
        "upgrade_allowed": upgrade_allowed,
        "windows": windows,
    }


def _significant(data: Optional[Dict[str, Any]]) -> Any:
    """The fields whose change forces a write; everything else waits for the write interval."""
    if not data:
        return None
    windows = {}
    for key, entry in (data.get("windows") or {}).items():
        if entry:
            windows[key] = (entry.get("level"), entry.get("hint"), entry.get("used_pct"),
                            round(entry.get("forecast_pct") or 0), entry.get("metering"),
                            entry.get("percent_change"))
    return (data.get("status"), data.get("tightest"), data.get("decision_allowed"),
            data.get("upgrade_allowed"), windows)


def _read_file() -> Optional[Dict[str, Any]]:
    data = read_json(paths.budget_file())
    return data if isinstance(data, dict) else None


def update_budget(snapshot: Optional[Snapshot], now: float, config: Config, changed: bool = True,
                  forecasts: Optional[tuple] = None) -> Dict[str, Any]:
    """Recompute budget.json if needed and write it when significant fields changed or it is getting old.

    `changed` says whether the snapshot changed since the last call; without a change and with a recent file,
    the forecast is not recomputed (keeps the statusline fast).
    """
    with locking.exclusive(paths.data_dir() / "budget.lock") as held:
        if not held:
            return _as_seen(_read_file(), now, config)  # a stale "ok" must not pass as fresh
        previous = _read_file()
        written_at = float(previous.get("written_at") or 0) if previous else 0.0
        recent = now - written_at < WRITE_INTERVAL_SECONDS
        if previous is not None and recent and not changed:
            return previous
        if snapshot is not None and forecasts is None:
            week, five, _ = build_forecasts(snapshot, now, config)
        else:
            week, five = (forecasts[0], forecasts[1]) if forecasts else (None, None)
        change = None
        if snapshot is not None and SEVEN_DAY in snapshot.windows:
            change = usagehours.current_percent_change(config, snapshot.windows[SEVEN_DAY].starts_at, now)
        result = compute_budget(snapshot, week, five, previous, config, now, change)
        if previous is not None and recent and _significant(previous) == _significant(result):
            return previous
        result["written_at"] = int(now)
        write_json_atomic(paths.budget_file(), result)
        return result


def read_budget(now: float, config: Config) -> Dict[str, Any]:
    """budget.json as readers should see it: unknown if missing, unreadable or the observation is stale."""
    return _as_seen(_read_file(), now, config)


def _as_seen(data: Optional[Dict[str, Any]], now: float, config: Config) -> Dict[str, Any]:
    if not data:
        return _unknown()
    if data.get("version") != SCHEMA_VERSION or data.get("status") != "ok":
        return _unknown(data.get("observed_at"))
    try:
        observed_at = float(data["observed_at"])
    except (KeyError, TypeError, ValueError):
        return _unknown()
    if now - observed_at > config.stale_after_minutes * 60:
        return _unknown(data["observed_at"])
    return data


def current_budget(snapshot: Optional[Snapshot], now: float, config: Config) -> Dict[str, Any]:
    """What `tokentempo budget --json` prints: the fresh file, else recomputed from the stored snapshot."""
    data = read_budget(now, config)
    if data.get("status") == "ok":
        return data
    data = update_budget(snapshot, now, config, changed=True)
    return data if data.get("status") == "ok" else _unknown(data.get("observed_at"))


def warning(data: Optional[Dict[str, Any]], now: float, config: Config) -> Optional[str]:
    """Which statusline warning the budget state calls for, or None while it is not tight."""
    if not config.statusline_warning:
        return None
    seen = _as_seen(data, now, config)
    if seen.get("status") == "ok":
        windows = seen.get("windows") or {}
        if any(entry and entry.get("level") == STATUS_LIMITED for entry in windows.values()):
            return WARN_LIMITED
        tightest = windows.get(seen.get("tightest")) if seen.get("tightest") else None
        if tightest and tightest.get("level") == STATUS_EASE:
            return WARN_TIGHT_BRAKE if config.agent_guard_enabled else WARN_TIGHT
        return None
    observed = seen.get("observed_at")
    # Never observed at all is a fresh install, not a silent failure.
    if (config.agent_guard_enabled and isinstance(observed, (int, float)) and not isinstance(observed, bool)
            and now - observed > UNKNOWN_VISIBLE_SECONDS):
        return WARN_UNKNOWN
    return None


# ---------------------------------------------------------------- reserve: factor after a planned consumption

def parse_share(value: Any) -> float:
    """A share of the weekly limit in percentage points (0 to 100); raises ValueError for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"invalid share: {value!r}")
    try:
        number = float(value)
    except ValueError:
        raise ValueError(f"invalid share: {value!r}") from None
    if not 0.0 <= number <= 100.0:  # also rejects nan
        raise ValueError(f"share must be between 0 and 100: {value!r}")
    return number


def reserve_state(data: Dict[str, Any], reserve_pct: float) -> Dict[str, Any]:
    """Week factor if ``reserve_pct`` points of the weekly limit were used up, computed like the current factor.

    The expected remaining use stays as forecast, only the room shrinks: the same formula as the budget state
    (``pace_factor``) with used and forecast both raised by the share. No factor (None) while the budget is
    unknown, early in the week, or when the forecast expects no further use.
    """
    week = (data.get("windows") or {}).get("week") if data.get("status") == "ok" else None
    if not week:
        return {"status": "unknown", "level": None, "decision_allowed": None, "factor_now": None, "factor": None}
    factor = None
    if week["level"] != STATUS_EARLY:
        factor = _finite(pace_factor(week["used_pct"] + reserve_pct, week["forecast_pct"] + reserve_pct))
    return {"status": "ok", "level": week["level"], "decision_allowed": data.get("decision_allowed"),
            "factor_now": week["factor"], "factor": round(factor, 3) if factor is not None else None}


def typical_week(log_hours: Optional[Dict[str, Any]], snapshot: Optional[Snapshot],
                 week: Optional[Forecast], now: float) -> Optional[Tuple[float, float]]:
    """(weighted tokens, % of the weekly limit) of a typical past week, from the calibration of the forecast.

    The calibration (``estimate_log_weeks``) converts the session-log activity of past weeks into percent of
    the limit with the forecast's ``k``, so both read the same value. The percent are those of the tariff that
    holds now, which is what the tokens of a planned use would cost. Both sides are medians over the same weeks.
    None without calibration.
    """
    window = snapshot.windows.get(SEVEN_DAY) if snapshot else None
    if window is None or week is None or not log_hours:
        return None
    estimates = estimate_log_weeks(log_hours, window.starts_at, week.k, [])
    values: Sequence[float] = log_hours.get("values") or []
    first_hour = int(log_hours.get("start_hour", 0))
    tokens: List[float] = []
    percents: List[float] = []
    for resets_at, percent in estimates:
        offset = (resets_at - WEEK_HOURS * 3600) // 3600 - first_hour
        total = sum(values[offset:offset + WEEK_HOURS])
        if total > 0 and percent > 0:
            tokens.append(total)
            percents.append(percent * week.tariff_now)
    if not tokens:
        return None
    return statistics.median(tokens), statistics.median(percents)
