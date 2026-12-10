"""Use cases: statusline hook, background collector, menu bar output, detail view."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import benchmark, budget, costs, doctor as doctor_module, guardstats, paths
from .config import Config, load_config, parse_float, save_config
from .forecast import MIN_WEEKS_STAGE3, completed_weeks, STATUS_EARLY, STATUS_EASE, STATUS_ON_PACE, STATUS_ROOM, Forecast
from .forecasts import HISTORY_DAYS, build_forecasts, current_rhythm, rhythm_inputs, store
from .i18n import STATUS_SYMBOLS, STRINGS, Translator, detect_language
from .jsonio import read_json, safe_text, write_json_atomic
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot, Window
from .render import explain, factor_text, render_detail
from .sources import (RateLimitedError, SourceError, fetch_usage, parse_statusline, plan_label, read_credentials,
                      read_shared_cache)
from .sessionlogs import build_history

TEXT_VARIANT = "︎"  # forces text (non-emoji) rendering of symbols like ⚠
# Written by the removed `/usage` fallback; dropped from collector.json on the next run.
RETIRED_STATE_KEYS = ("last_probe_at", "probe_error", "probe_disabled")
CLI_PATH = Path(__file__).resolve().parent.parent / "cli.py"


# ---------------------------------------------------------------- state helpers

def load_snapshot() -> Optional[Snapshot]:
    return Snapshot.from_dict(read_json(paths.state_file()))


def _same_values(a: Optional[Snapshot], b: Snapshot) -> bool:
    if a is None or set(a.windows) != set(b.windows):
        return False
    return all(abs(a.windows[n].used_pct - w.used_pct) < 0.05 and abs(a.windows[n].resets_at - w.resets_at) < 60
               for n, w in b.windows.items())


# Within one window, usage only goes up. Several Claude Code sessions each report the
# limits from their own last response, so an idle session can send an older, lower value.
SAME_RESET_SECONDS = 15 * 60
EARLY_RESET_DROP = 10.0       # a drop this large may be a real (early) reset ...
EARLY_RESET_CONFIRM_S = 60    # ... once a second reading at least this much later agrees


def merge_monotonic(previous: Optional[Snapshot], snapshot: Snapshot, now: float) -> Snapshot:
    """Keep the higher value of a window when a lower reading arrives for the same reset."""
    if previous is None:
        return snapshot
    pending = read_json(paths.pending_drop_file(), {})
    pending = pending if isinstance(pending, dict) else {}
    changed_pending = False
    windows = dict(snapshot.windows)
    for name, window in snapshot.windows.items():
        old = previous.windows.get(name)
        if old is None or abs(old.resets_at - window.resets_at) > SAME_RESET_SECONDS or window.used_pct >= old.used_pct:
            if name in pending:
                pending.pop(name)
                changed_pending = True
            continue
        drop = old.used_pct - window.used_pct
        if drop >= EARLY_RESET_DROP:
            seen = pending.get(name)
            if (isinstance(seen, dict) and abs(float(seen.get("used", -99)) - window.used_pct) <= 1.0
                    and now - float(seen.get("first_seen", now)) >= EARLY_RESET_CONFIRM_S):
                pending.pop(name)
                changed_pending = True
                continue  # confirmed early reset: accept the lower value
            if not isinstance(seen, dict) or abs(float(seen.get("used", -99)) - window.used_pct) > 1.0:
                pending[name] = {"used": window.used_pct, "first_seen": now}
                changed_pending = True
        windows[name] = Window(name, old.used_pct, old.resets_at)
    if changed_pending:
        write_json_atomic(paths.pending_drop_file(), pending)
    return Snapshot(observed_at=snapshot.observed_at, source=snapshot.source, windows=windows, plan=snapshot.plan)


def save_snapshot(snapshot: Snapshot, previous: Optional[Snapshot]) -> None:
    if snapshot.plan is None and previous is not None:
        snapshot.plan = previous.plan
    write_json_atomic(paths.state_file(), snapshot.to_dict())


# ---------------------------------------------------------------- statusline hook

def handle_statusline(raw_input: str, config: Optional[Config] = None, now: Optional[float] = None) -> str:
    """Process statusline JSON from Claude Code and return the text to display.

    Must never raise: a crashing statusline would disturb Claude Code.
    """
    config = config or load_config()
    current = now if now is not None else time.time()
    try:
        payload = json.loads(raw_input) if raw_input.strip() else None
    except ValueError:
        payload = None
    snapshot = parse_statusline(payload, now=current)
    changed = False
    if snapshot is not None:
        try:
            previous = load_snapshot()
            snapshot = merge_monotonic(previous, snapshot, current)
            changed = previous is None or not _same_values(previous, snapshot)
            # Refresh the file only when values changed or it is getting old, to keep writes rare.
            if changed or current - previous.observed_at > 300:
                save_snapshot(snapshot, previous)
            store().record(snapshot)
        except Exception as exc:  # noqa: BLE001 - never break the statusline
            print(f"tokentempo: {exc}", file=sys.stderr)
    shown = snapshot or load_snapshot()
    budget_state = _update_budget(shown, current, config, changed)

    # The language lookup starts a process (`defaults`); the chained case only needs it for a segment.
    t: Optional[Translator] = None
    if config.chain_statusline_command:
        text = _run_chained(config.chain_statusline_command, raw_input)
    else:
        t = Translator(detect_language(config.language))
        text = menu_title(t, shown, config, current, for_statusline=True) if shown is not None else ""
    kind = _warning_kind(budget_state, current, config)
    if kind is None:
        return text
    t = t or Translator(detect_language(config.language))
    label = t('warn.' + kind)
    if kind in (budget.WARN_TIGHT_BRAKE, budget.WARN_TIGHT):
        limit_at = _limit_at_of(budget_state, current)
        if limit_at is not None:
            label += f" · {t('warn.limit_at', time=t.when_short(limit_at, current))}"
    segment = f"{_WARNING_STYLES[kind]}{label}\x1b[0m"
    return f"{text} · {segment}" if text else segment


# ANSI styles of the warning segments; the text carries the meaning on its own (colour is never the only signal).
_WARNING_STYLES = {budget.WARN_LIMITED: "\x1b[1;31m", budget.WARN_TIGHT_BRAKE: "\x1b[31m",
                   budget.WARN_TIGHT: "\x1b[33m", budget.WARN_UNKNOWN: "\x1b[90m"}


def _warning_kind(budget_state: Optional[Dict[str, object]], now: float, config: Config) -> Optional[str]:
    try:
        return budget.warning(budget_state, now, config)
    except Exception as exc:  # noqa: BLE001 - never break the statusline
        print(f"tokentempo: warning: {exc}", file=sys.stderr)
        return None


_MAX_LIMIT_AHEAD_SECONDS = 8 * 86400  # the longest window is a week


def _limit_at_of(budget_state: Optional[Dict[str, object]], now: float) -> Optional[float]:
    """Expected limit time of the tightest window; None if missing, past or not within the next 8 days.

    budget.json is a file anyone can edit, and the statusline must not fail on its content.
    """
    try:
        windows = (budget_state or {}).get("windows") or {}
        entry = windows.get((budget_state or {}).get("tightest")) or {}
        value = entry.get("limit_at")
    except (AttributeError, TypeError):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not now < value <= now + _MAX_LIMIT_AHEAD_SECONDS:
        return None
    return float(value)


def _update_budget(snapshot: Optional[Snapshot], now: float, config: Config, changed: bool = True,
                   forecasts: Optional[tuple] = None) -> Optional[Dict[str, object]]:
    """Keep budget.json current for agents and return its state; never lets an error reach the caller."""
    try:
        return budget.update_budget(snapshot, now, config, changed=changed, forecasts=forecasts)
    except Exception as exc:  # noqa: BLE001 - budget state is optional for every caller
        print(f"tokentempo: budget: {exc}", file=sys.stderr)
        return None


def _run_chained(command: str, raw_input: str) -> str:
    try:
        result = subprocess.run(command, shell=True, input=raw_input, capture_output=True,
                                text=True, timeout=5, check=False)
        return result.stdout.rstrip("\n")
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ---------------------------------------------------------------- collector

def mac_idle_seconds() -> Optional[float]:
    """Seconds since the last keyboard/mouse input, or None if unknown."""
    try:
        output = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True,
                                text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in output.splitlines():
        if '"HIDIdleTime"' in line:
            try:
                return int(line.split("=")[-1].strip()) / 1e9
            except ValueError:
                return None
    return None


BENCH_MAX_SECONDS = 5.0


def _run_bench(state: Dict[str, object], now: float, clock: Callable[[], float] = time.monotonic,
               run: Optional[Callable[..., Dict[str, object]]] = None) -> None:
    """Run the bench once a day and store its result; never raises (SystemExit aside).

    The day is written before the run, so an attempt the app cancels after its time limit counts too
    and `collect --force` does not repeat it. The 5 seconds do not limit the run, they only discard a
    result that took longer.
    """
    try:
        _bench_once(state, now, clock, run)
    except OSError:
        # The collector's own result is already stored; a full disk or missing permission only costs the bench.
        pass


def _bench_once(state: Dict[str, object], now: float, clock: Callable[[], float],
                run: Optional[Callable[..., Dict[str, object]]]) -> None:
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    if state.get("bench_day") == today:
        return
    state["bench_day"] = today
    write_json_atomic(paths.collector_state_file(), state)
    started = clock()
    try:
        history, log_hours = rhythm_inputs(now)
        result = (run or benchmark.run)(history, log_hours, now)
    except Exception as exc:  # noqa: BLE001 - the bench must never stop a collector cycle
        state["bench_error"] = str(exc)
        write_json_atomic(paths.collector_state_file(), state)
        return
    elapsed = clock() - started
    if elapsed > BENCH_MAX_SECONDS:
        state["bench_slow"] = round(elapsed, 1)
        write_json_atomic(paths.collector_state_file(), state)
        return
    write_json_atomic(paths.benchmark_file(), result)
    stale = [state.pop("bench_error", None), state.pop("bench_slow", None)]
    if any(value is not None for value in stale):
        write_json_atomic(paths.collector_state_file(), state)


def collect(force: bool = False, config: Optional[Config] = None, now: Optional[float] = None) -> str:
    """Run one collector cycle (started by launchd every 15 minutes).

    Returns a short description of what happened (for logs and tests).
    """
    config = config or load_config()
    current = now if now is not None else time.time()
    state: Dict[str, object] = read_json(paths.collector_state_file(), default={}) or {}
    for key in RETIRED_STATE_KEYS:
        state.pop(key, None)
    base = config.poll_base_minutes * 60
    interval = float(state.get("interval", base) or base)

    def finish(outcome: str, next_interval: float) -> str:
        next_interval = max(base, min(next_interval, config.poll_max_minutes * 60))
        state.update(interval=next_interval, next_poll_at=current + next_interval,
                     last_run=current, last_outcome=outcome)
        write_json_atomic(paths.collector_state_file(), state)
        _update_budget(load_snapshot(), current, config)
        _run_bench(state, current)
        return outcome

    try:
        bootstrap(now=current)
    except Exception as exc:  # noqa: BLE001 - the cold start must never block collecting
        state["bootstrap_error"] = str(exc)
    if not force and current < float(state.get("next_poll_at", 0) or 0):
        return "waiting"

    # Source order (see docs/data-sources.md):
    #   1. statusline rate_limits (pushed by the hook, local)
    #   2. shared caches of other local tools (local file read, no request)
    #   3. OAuth usage endpoint (opt-in; cross-check only when no shared cache is fresh)
    #   4. last known value, shown with its age
    # Conflicts are resolved by merge_monotonic: same window -> higher value, new window -> newer.
    snapshot = load_snapshot()
    max_age = config.stale_after_minutes * 60
    shared = read_shared_cache(config.shared_caches, current, max_age)
    if shared is not None:
        if snapshot is not None:
            shared.plan = snapshot.plan
        merged = merge_monotonic(snapshot, shared, current)
        if snapshot is None or merged.observed_at > snapshot.observed_at:
            if not _same_values(snapshot, merged):
                store().record(merged)
            save_snapshot(merged, snapshot)
            snapshot = merged
    fresh_data = bool(snapshot and current - snapshot.observed_at < max_age)
    crosscheck = fresh_data and shared is None and config.api_fallback and config.api_crosscheck
    if fresh_data and not crosscheck:
        return finish("fresh-shared-cache" if shared is not None else "fresh", base)
    if not config.api_fallback:
        return finish("stale-no-fallback", base)
    if not force:
        idle = mac_idle_seconds()
        if idle is not None and idle > config.idle_pause_minutes * 60:
            return finish("idle", interval)

    # Fallback (opt-in): the undocumented OAuth usage endpoint.
    credentials = read_credentials()
    if not credentials:
        return finish("no-credentials", interval * 2)
    try:
        fresh = fetch_usage(credentials, now=current)
    except RateLimitedError:
        return finish("rate-limited", max(interval * 2, 3600))
    except SourceError as exc:
        state["last_error"] = str(exc)
        return finish("error", interval * 2)

    fresh.plan = plan_label(credentials)
    fresh = merge_monotonic(snapshot, fresh, current)
    changed = not _same_values(snapshot, fresh)
    save_snapshot(fresh, snapshot)
    store().record(fresh)
    return finish("changed" if changed else "unchanged", base if changed else interval * 2)


# ---------------------------------------------------------------- forecasts

def bootstrap(force: bool = False, now: Optional[float] = None) -> str:
    """Start-up run: rebuild a history from Claude Code session logs while own data is thin.

    Skipped once enough real weeks are recorded; otherwise refreshed at most daily.
    """
    current = now if now is not None else time.time()
    if not force:
        weeks = completed_weeks(store().samples(SEVEN_DAY, since=int(current - HISTORY_DAYS * 86400)), current)
        if len(weeks) >= MIN_WEEKS_STAGE3:
            return "enough-own-data"
        cached = read_json(paths.session_history_file())
        if isinstance(cached, dict) and current - float(cached.get("generated_at", 0)) < 86400:
            return "cached"
    history = build_history(now=current)
    if history is None:
        return "no-session-logs"
    write_json_atomic(paths.session_history_file(), history)
    return f"rebuilt from {history['files']} session files"


# ---------------------------------------------------------------- menu bar

def _sym(status: str) -> str:
    return STATUS_SYMBOLS[status] + TEXT_VARIANT


def age_shown_after(config: Config) -> int:
    """Seconds after which a displayed value carries its age. The one place for this limit: the statusline
    reads it here and `json` hands it to the app."""
    return config.stale_after_minutes * 60 * 2


def menu_title(t: Translator, snapshot: Snapshot, config: Config, now: float, for_statusline: bool = False) -> str:
    week, five, _ = build_forecasts(snapshot, now)
    if week is None and five is None:
        return t("no_data_short")
    main = week or five
    assert main is not None
    status = main.status
    forecast = "" if status == STATUS_EARLY or main.used >= 100 else f" ▸ {round(main.point)} %"
    parts = [f"{_sym(status)} {round(main.used)} %{forecast}"]
    if config.bar_mode == "full" and week:
        parts[0] = f"{_sym(status)} W {round(week.used)} %{forecast} · {t('elapsed').split()[0]} {round(week.elapsed)} %"
    if five and week:
        parts.append(f"5h {round(five.used)} %")
    age = now - snapshot.observed_at
    if age > age_shown_after(config):
        parts.append(f"({t.duration(age)})")
    calm = (STATUS_ROOM, STATUS_ON_PACE, STATUS_EARLY)
    if config.bar_mode == "quiet" and not for_statusline and status in calm:
        if not five or five.status in calm:
            return "◦"
    return " · ".join(parts)


def _item(text: str, **params: str) -> str:
    clean = text.replace("|", "¦")
    if not params:
        return clean
    # SwiftBar accepts double-quoted parameter values (needed for paths with spaces).
    rendered = " ".join(f'{k}="{v}"' if " " in v else f"{k}={v}" for k, v in params.items())
    return f"{clean} | {rendered}"


def _action(label: str, *args: str) -> str:
    params = {"bash": sys.executable, "param1": str(CLI_PATH),
              "terminal": "false", "refresh": "true"}
    for i, arg in enumerate(args, start=2):
        params[f"param{i}"] = arg
    return _item(label, **params)


def menu(config: Optional[Config] = None, now: Optional[float] = None) -> str:
    """SwiftBar plugin output."""
    config = config or load_config()
    current = now if now is not None else time.time()
    t = Translator(detect_language(config.language))
    snapshot = load_snapshot()
    lines: List[str] = []
    if snapshot is None or not snapshot.active_windows(current):
        lines += [t("no_data_short"), "---", t("no_data")]
    else:
        week, five, _ = build_forecasts(snapshot, current)
        lines += [_item(menu_title(t, snapshot, config, current), font="Menlo", size="13"), "---"]
        if week:
            window = snapshot.windows[SEVEN_DAY]
            lines.append(f"{t('week')}: {_sym(week.status)} {t('status.' + week.status)} {factor_text(t, week)}".rstrip())
            lines.append(explain(t, week))
            lines.append(f"{t.pct(week.used)} {t('used')} · {t.pct(week.elapsed)} {t('elapsed')}")
            if week.status != STATUS_EARLY:
                band = (f"{round(week.low)}–{round(week.high)} %" if week.low is not None and week.high is not None
                        else t.pct(week.point))
                lines.append(f"{t('forecast')}: {band}")
            if week.limit_at and week.status == STATUS_EASE:
                lines.append(f"{t('limit_at')}: {t.when(week.limit_at)}")
            lines.append(f"{t('reset')} {t.when(window.resets_at)} · {t('remaining')} {t.duration(window.resets_at - current)}")
            lines.append(f"{t('daily_budget')}: {t.number(week.daily_budget or 0)} % {t('per_day')}")
        if five:
            window = snapshot.windows[FIVE_HOUR]
            lines += ["---", f"{t('five')}: {_sym(five.status)} {t('status.' + five.status)} · {t.pct(five.used)} "
                      f"{factor_text(t, five)}".rstrip(),
                      t("five.calc", elapsed=round(five.elapsed), fc=round(five.point)),
                      t("reset_in", duration=t.duration(window.resets_at - current))]
        lines += ["---", _action(t("open_details"), "detail", "--open")]
        name = t({"statusline": "source.statusline", "shared-cache": "source.cache"}.get(snapshot.source, "source.api"))
        lines.append(_item(f"{t('updated')}: {name} · {t('source.age', age=t.duration(current - snapshot.observed_at))}",
                           size="11"))
        if snapshot.plan:
            lines.append(_item(f"{t('plan')}: {snapshot.plan}", size="11"))
    lines += ["---", _action(t("refresh"), "collect", "--force"),
              _action(t("api_on") if config.api_fallback else t("api_off"),
                      "config", "api_fallback", "off" if config.api_fallback else "on")]
    return "\n".join(lines)


# ---------------------------------------------------------------- detail view

COSTS_CACHE_SECONDS = 15 * 60
COSTS_DETAIL_DAYS = 7
COSTS_DETAIL_LIMIT = 5


def costs_detail(now: float) -> Optional[Dict[str, object]]:
    """Compact costs report for the detail view; reading the logs takes seconds, so it is cached for 15 minutes.

    The cache holds the same sums as `costs --json` (project, branch, role, tokens), no message text.
    A missing, damaged or future-dated cache is rebuilt; a failing rebuild gives no section.
    """
    saved = read_json(paths.costs_cache_file(), default=None)
    if (isinstance(saved, dict) and isinstance(saved.get("saved_at"), (int, float))
            and 0 <= now - saved["saved_at"] < COSTS_CACHE_SECONDS and isinstance(saved.get("data"), dict)
            and {"main", "subagent", "features", "roles", "total_weighted", "window_days"} <= set(saved["data"])
            and isinstance(saved["data"]["main"], dict) and isinstance(saved["data"]["subagent"], dict)):
        return saved["data"]
    try:
        data = costs_report(COSTS_DETAIL_DAYS, COSTS_DETAIL_LIMIT, now=now)
        write_json_atomic(paths.costs_cache_file(), {"saved_at": int(now), "data": data})
    except (OSError, ValueError):
        return None
    return data


def detail(open_in_browser: bool = False, config: Optional[Config] = None, now: Optional[float] = None) -> str:
    config = config or load_config()
    current = now if now is not None else time.time()
    t = Translator(detect_language(config.language))
    snapshot = load_snapshot() or Snapshot(observed_at=int(current), source="statusline")
    week, five, rhythm_data = build_forecasts(snapshot, current)
    target = paths.detail_file()
    target.write_text(render_detail(t, snapshot, week, five, rhythm_data, current,
                                    guardstats.report(current), costs_detail(current)), encoding="utf-8")
    if open_in_browser:
        subprocess.run(["open", str(target)], check=False)
    return str(target)


# ---------------------------------------------------------------- machine-readable output

def _json_number(value: Optional[float]) -> Optional[float]:
    if value is None or value != value or value in (float("inf"), float("-inf")):
        return None
    return round(value, 3)


def _forecast_dict(fc: Forecast, window_resets_at: int, window_starts_at: int) -> Dict[str, object]:
    return {
        "window": fc.window, "status": fc.status, "stage": fc.stage,
        "used": _json_number(fc.used), "elapsed": _json_number(fc.elapsed), "point": _json_number(fc.point),
        "low": _json_number(fc.low), "high": _json_number(fc.high), "factor": _json_number(fc.factor),
        "target_now": _json_number(fc.target_now), "limit_at": fc.limit_at,
        "daily_budget": _json_number(fc.daily_budget), "pace_24h": _json_number(fc.pace_24h),
        "pace_avg_24h": _json_number(fc.pace_avg_24h), "typical_now": _json_number(fc.typical_now),
        "typical_now_estimated": fc.typical_now_estimated,
        "accuracy": _json_number(fc.accuracy), "weeks_of_history": fc.weeks_of_history,
        "confidence": _json_number(fc.confidence), "log_weeks": fc.log_weeks,
        "measured_days": _json_number(fc.measured_days),
        "resets_at": window_resets_at, "starts_at": window_starts_at,
        "curve": [[round(h, 2), round(v, 2)] for h, v in fc.curve],
        "band": [[round(h, 2), round(lo, 2), round(hi, 2)] for h, lo, hi in fc.band],
        "fair_curve": [[h, round(v, 2)] for h, v in fc.fair_curve],
        "current_hourly": [round(v, 2) for v in fc.current_hourly],
        "reconstructed_until": _json_number(fc.reconstructed_until),
        "reconstructed_value": _json_number(fc.reconstructed_value),
        "pace_24h_estimated": fc.pace_24h_estimated,
        "past_weeks": [[r, round(v, 1)] for r, v in fc.past_weeks],
        "estimated_weeks": [[r, round(v, 1)] for r, v in fc.estimated_weeks],
    }


def _rhythm_output(data: Optional[Dict[str, object]]) -> Optional[Dict[str, object]]:
    """The rhythm as printed: weighted tokens from the logs as whole numbers, own measurements in two decimals.

    The forecast keeps computing with the unrounded matrix; only this copy is rounded.
    """
    if data is None:
        return None
    places = None if data.get("source") == "logs" else 2
    matrix = [[round(v, places) for v in row] for row in data["matrix"]]  # type: ignore[attr-defined]
    return {**data, "matrix": matrix}


def export_json(config: Optional[Config] = None, now: Optional[float] = None, costs: bool = True) -> str:
    """Everything a UI needs, as JSON (used by the desktop app).

    Without `costs` the slow cost report is skipped and the field is `null`, as when the report fails."""
    config = config or load_config()
    current = now if now is not None else time.time()
    snapshot = load_snapshot()
    result: Dict[str, object] = {"version": EXPORT_VERSION, "now": int(current), "api_fallback": config.api_fallback,
                                 "language": detect_language(config.language),
                                 "language_setting": config.language if config.language in LANGUAGE_VALUES else "auto",
                                 "snapshot": None, "week": None, "five": None, "rhythm": None,
                                 "guard_stats": guardstats.report(current), "costs": costs_detail(current) if costs else None}
    collector = read_json(paths.collector_state_file(), default={}) or {}
    result["collector"] = {k: collector.get(k) for k in ("last_run", "last_outcome", "next_poll_at")}
    if snapshot is not None:
        result["snapshot"] = {"observed_at": snapshot.observed_at, "source": snapshot.source, "plan": snapshot.plan,
                              "age_seconds": int(current - snapshot.observed_at),
                              "age_shown_after": age_shown_after(config)}
        week, five, rhythm_data = build_forecasts(snapshot, current)
        _update_budget(snapshot, current, config, forecasts=(week, five))
        if week:
            w = snapshot.windows[SEVEN_DAY]
            result["week"] = _forecast_dict(week, w.resets_at, w.starts_at)
        if five:
            w = snapshot.windows[FIVE_HOUR]
            result["five"] = _forecast_dict(five, w.resets_at, w.starts_at)
        result["rhythm"] = _rhythm_output(rhythm_data)
    return json.dumps(result, ensure_ascii=False)


def budget_json(config: Optional[Config] = None, now: Optional[float] = None) -> str:
    """budget.json for agents: the file if its observation is fresh, otherwise computed from the stored state."""
    config = config or load_config()
    current = now if now is not None else time.time()
    return json.dumps(budget.current_budget(load_snapshot(), current, config), ensure_ascii=False)


def rhythm_json(now: Optional[float] = None) -> str:
    """Weekly rhythm as in `tokentempo json` ("rhythm"), also without a snapshot; `null` without data."""
    return json.dumps(_rhythm_output(current_rhythm(now if now is not None else time.time())), ensure_ascii=False)


def benchmark_data(now: Optional[float] = None) -> Dict[str, object]:
    """The bench computed fresh from the stored samples and session history (no time limit)."""
    current = now if now is not None else time.time()
    history, log_hours = rhythm_inputs(current)
    return benchmark.run(history, log_hours, current)


def benchmark_json(now: Optional[float] = None) -> str:
    return json.dumps(benchmark_data(now), ensure_ascii=False)


def benchmark_text(now: Optional[float] = None, config: Optional[Config] = None) -> str:
    return benchmark.format_table(benchmark_data(now), Translator(detect_language((config or load_config()).language)))


def guard_stats_json(days: object = guardstats.DEFAULT_DAYS, now: Optional[float] = None) -> str:
    """Evaluation of the guard log as JSON (same output for `guard-stats --json` and the MCP tool)."""
    return json.dumps(guardstats.report(now, days), ensure_ascii=False)


def guard_stats_text(config: Optional[Config] = None, days: object = guardstats.DEFAULT_DAYS,
                     now: Optional[float] = None) -> str:
    return guardstats.format_table(guardstats.report(now, days),
                                   Translator(detect_language((config or load_config()).language)))


def doctor(as_json: bool = False, home: Optional[Path] = None, now: Optional[float] = None,
           config: Optional[Config] = None) -> "tuple[int, str]":
    """Setup check as (exit code, output): 1 if any item is an error, else 0 (warnings do not fail)."""
    config = config or load_config()
    data = doctor_module.run(home=home, now=now, config=config)
    t = Translator(detect_language(config.language))
    text = (json.dumps(doctor_module.localized(data, t), ensure_ascii=False) if as_json
            else doctor_module.format_table(data, t))
    return (1 if data["status"] == doctor_module.ERROR else 0), text


def costs_baseline(force: bool = False, now: Optional[float] = None) -> "tuple[int, str]":
    """Write the baseline once; a second run needs ``force``. Returns (exit code, output)."""
    target = paths.baseline_file()
    if target.exists() and not force:
        return 1, f"Baseline exists: {target}. Use --force to overwrite it."
    result = costs.baseline(now=now)
    write_json_atomic(target, result)
    return 0, json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)


def costs_compare(days: object = None, now: Optional[float] = None) -> Dict[str, object]:
    """Current model shares next to ``baseline.json``; ``status`` is ok, no_baseline or invalid_baseline.

    The window defaults to the baseline's own length. Raises ValueError for an invalid ``days``.
    """
    if days is not None:
        costs.check_days(days)
    target = paths.baseline_file()
    if not target.exists():
        return {"status": "no_baseline"}
    saved = read_json(target)
    if not costs.valid_baseline(saved):
        return {"status": "invalid_baseline"}
    window = days if days is not None else saved["window_days"]
    return costs.compare_baseline(saved, costs.baseline(now=now, days=costs.whole_days(window)))


def costs_compare_json(data: Dict[str, object]) -> str:
    """Comparison as JSON (same output for `costs --compare-baseline --json` and the MCP tool)."""
    return json.dumps(data, ensure_ascii=False)


def costs_compare_text(data: Dict[str, object], config: Optional[Config] = None) -> str:
    t = Translator(detect_language((config or load_config()).language))
    if data["status"] == "no_baseline":
        return t("costs.cmp_none")
    if data["status"] == "invalid_baseline":
        return t("costs.cmp_invalid")
    return costs.format_compare(data, t)


def costs_report(days: float = costs.REPORT_DAYS, limit: object = costs.DEFAULT_LIMIT,
                 project: object = None, branch: object = None, now: Optional[float] = None) -> Dict[str, object]:
    """Compact costs report; raises ValueError for invalid options (checked here for every caller)."""
    limit = costs.check_options(limit, project, branch)
    return costs.limited(costs.report(now=now, days=days, project=project, branch=branch), limit, project, branch)


def costs_json(days: float = costs.REPORT_DAYS, limit: object = costs.DEFAULT_LIMIT, project: object = None,
               branch: object = None, now: Optional[float] = None) -> str:
    """Costs per feature and role as JSON (same output for `costs --json` and the MCP tool)."""
    return json.dumps(costs_report(days, limit, project, branch, now), ensure_ascii=False)


def costs_text(days: float = costs.REPORT_DAYS, now: Optional[float] = None, config: Optional[Config] = None,
               limit: object = costs.DEFAULT_LIMIT, project: object = None, branch: object = None) -> str:
    data = costs_report(days, limit, project, branch, now)
    return costs.format_table(data, Translator(detect_language((config or load_config()).language)))


# ---------------------------------------------------------------- reserve

RESERVE_VERSION = 2
EXPORT_VERSION = 2
ESTIMATE_NOTE = "rough estimate"
NO_BASIS_NOTE = "no basis"

# `note` in the JSON is a fixed English text whatever `language` says; the text output translates it from the status.
_LIKE_NOTES = {
    "no_basis": NO_BASIS_NOTE,
    "branch_not_found": "branch not found in the window",
    "ambiguous": "branch in several projects, give the project",
    "no_calibration": "no calibration from the session logs",
    "unknown": "budget unknown",
}


def reserve(reserve_pct: object = None, like: Optional[str] = None, project: Optional[str] = None,
            days: Optional[float] = None, config: Optional[Config] = None, now: Optional[float] = None,
            cwd: Optional[str] = None) -> Dict[str, object]:
    """Week factor after a planned consumption: a given share, or the estimated share of a feature branch.

    Raises ValueError for invalid input. Never invents a number: no budget, no calibration, no basis or no
    branch give ``null`` for share and factor.
    """
    if (reserve_pct is None) == (like is None):
        raise ValueError("give exactly one of reserve and branch")
    if like is None and (project is not None or days is not None):
        raise ValueError("project and days only go with branch")
    if days is None:
        days = costs.REPORT_DAYS
    config = config or load_config()
    current = now if now is not None else time.time()
    snapshot = load_snapshot()
    data = budget.current_budget(snapshot, current, config)
    result: Dict[str, object] = {"version": RESERVE_VERSION, "estimate": like is not None,
                                 "reserve_pct": None, "factor": None}
    if like is None:
        share = budget.parse_share(reserve_pct)
        result.update(budget.reserve_state(data, share))
        result["reserve_pct"] = share
        return result
    if not isinstance(like, str) or not like.strip():
        raise ValueError("branch must be a non-empty string")
    days = costs.check_days(days)
    result.update(budget.reserve_state(data, 0.0))
    result.update({"note": ESTIMATE_NOTE, "branch": like, "features_measured": None,
                   "min_features": costs.MIN_FEATURES, "feature_tokens": None, "typical_week_tokens": None,
                   "typical_week_pct": None, "window_days": costs.whole_days(days), "projects": []})
    result["factor"] = None

    def stop(status: str) -> Dict[str, object]:
        result["status"] = status
        result["note"] = _LIKE_NOTES.get(status, ESTIMATE_NOTE)
        return result

    if result["status"] != "ok":
        return stop("unknown")
    week = build_forecasts(snapshot, current)[0] if snapshot else None
    typical = budget.typical_week(read_json(paths.session_history_file()), snapshot, week, current)
    if typical is None:
        return stop("no_calibration")
    basis = costs.feature_basis(costs.report(now=current, days=days, rounded=False), like, project,
                                cwd if cwd is not None else os.getcwd())
    result.update({"features_measured": basis["features_measured"], "projects": basis["projects"]})
    if basis["status"] != "ok":
        return stop(basis["status"])
    tokens, typical_pct = basis["weighted"], typical[1]
    share = round(tokens / typical[0] * typical_pct, 1)
    result.update(budget.reserve_state(data, share))
    result.update({"reserve_pct": share, "feature_tokens": tokens, "typical_week_tokens": round(typical[0]),
                   "typical_week_pct": round(typical_pct, 1), "note": ESTIMATE_NOTE})
    return result


def reserve_json(reserve_pct: object = None, like: Optional[str] = None, project: Optional[str] = None,
                 days: Optional[float] = None, now: Optional[float] = None) -> str:
    """Same output for `budget --reserve... --json` and the MCP tool."""
    return json.dumps(reserve(reserve_pct, like, project, days, now=now), ensure_ascii=False)


def reserve_text(data: Dict[str, object], config: Optional[Config] = None) -> str:
    """Plain text for a `reserve` result."""
    t = Translator(detect_language((config or load_config()).language))
    lines = []
    if data["estimate"]:
        lines.append(t("reserve.branch", branch=safe_text(data["branch"]), tokens=t.integer(data["feature_tokens"]),
                       days=t.number(data["window_days"], 4, trim=True), measured=data["features_measured"] or 0,
                       minimum=data["min_features"]))
    if data["status"] == "unknown":
        lines.append(t("reserve.unknown"))
        return "\n".join(lines)
    if data["reserve_pct"] is None:
        note = f"reserve.{data['status']}" if data["status"] in _LIKE_NOTES else "reserve.estimate"
        lines.append(t("reserve.no_value", note=t(note)))
        return "\n".join(lines)
    suffix = f" ({t('reserve.estimate')})" if data["estimate"] else ""
    lines.append(t("reserve.line", pct=t.number(data["reserve_pct"], 1, trim=True), suffix=suffix))
    if data["factor"] is None:
        lines.append(t("reserve.factor_none", level=data["level"]))
    else:
        lines.append(t("reserve.factor", factor=t.number(data["factor"], 2, trim=True),
                       now=t.number(data["factor_now"], 2, trim=True), level=data["level"]))
    if data["estimate"]:
        lines.append(t("reserve.share", tokens=t.integer(data["typical_week_tokens"]),
                       pct=t.number(data["typical_week_pct"], 1, trim=True)))
    return "\n".join(lines)


# ---------------------------------------------------------------- config

LANGUAGE_VALUES = ("auto", *STRINGS)


def set_config(key: str, value: str) -> str:
    config = load_config()
    if not hasattr(config, key):
        raise SystemExit(f"unknown setting: {key}")
    if key == "language" and value not in LANGUAGE_VALUES:
        raise SystemExit(f"invalid value for {key}: {value} (one of {', '.join(LANGUAGE_VALUES)} expected)")
    current = getattr(config, key)
    if isinstance(current, bool):
        setattr(config, key, value.lower() in ("1", "true", "on", "yes"))
    elif isinstance(current, float):
        number = parse_float(key, value)
        if number is None:
            raise SystemExit(f"invalid value for {key}: {value}")
        setattr(config, key, number)
    elif isinstance(current, int):
        try:
            number = int(value)
        except ValueError:
            number = 0
        if number <= 0:
            raise SystemExit(f"invalid value for {key}: {value} (positive whole number expected)")
        setattr(config, key, number)
    elif isinstance(current, list):
        items = [item.strip() for item in value.split(",") if item.strip()]
        setattr(config, key, [] if items == ["none"] else items)
    else:
        setattr(config, key, value)
    save_config(config)
    return f"{key} = {getattr(config, key)}"
