"""Use cases: statusline hook, background collector, statusline title, JSON export."""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence

from . import (__version__, benchmark, budget, changes, costs, doctor as doctor_module, guardstats, historycopy,
               locking, metering, ownentries, paths, sessionlogs, usagehours)
from .config import LANGUAGE_VALUES, Config, ConfigError, load_config, parse_setting, read_raw_config
from .forecast import WEEK_HOURS, STATUS_EARLY, Forecast
from .forecasts import (DISPLAY_WAIT_SECONDS, build_forecasts, current_rhythm, effective_periods, rhythm_inputs,
                        store)
from .i18n import STATUS_SYMBOLS, Translator, detect_language
from .jsonio import TEMP_PREFIX, encodable, read_json, safe_text, write_json_atomic
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot, Window
from .sources import (RateLimitedError, SourceError, fetch_usage, parse_statusline, plan_label, read_credentials,
                      read_shared_cache)

if TYPE_CHECKING:
    from . import installer

TEXT_VARIANT = "︎"  # forces text (non-emoji) rendering of symbols like ⚠
# Written by the removed `/usage` fallback; dropped from collector.json on the next run.
RETIRED_STATE_KEYS = ("last_probe_at", "probe_error", "probe_disabled")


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
            # A skipped sample comes with the next call: `record` compares with the last stored one.
            store(DISPLAY_WAIT_SECONDS).record(snapshot)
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
        text = menu_title(t, shown, config, current) if shown is not None else ""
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
               run: Optional[Callable[..., Dict[str, object]]] = None, config: Optional[Config] = None) -> None:
    """Run the bench once a day and after a change of the converting periods, and store its result;
    never raises (SystemExit aside).

    The day is written before the run, so an attempt the app cancels after its time limit counts too
    and `collect --force` does not repeat it. The 5 seconds do not limit the run, they only discard a
    result that took longer.
    """
    try:
        _bench_once(state, now, clock, run, effective_periods(config, now).converting)
    except OSError:
        # The collector's own result is already stored; a full disk or missing permission only costs the bench.
        pass


def _save_state(state: Dict[str, object]) -> None:
    historycopy.keep_note(state)  # another run may have healed the history since `state` was read
    write_json_atomic(paths.collector_state_file(), state)


def _bench_once(state: Dict[str, object], now: float, clock: Callable[[], float],
                run: Optional[Callable[..., Dict[str, object]]], periods: Sequence[metering.Period]) -> None:
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    used = benchmark.listed(periods)
    if state.get("bench_day") == today and state.get("bench_periods", []) == used:
        return
    state.update(bench_day=today, bench_periods=used)
    _save_state(state)
    started = clock()
    try:
        history, log_hours = rhythm_inputs(now)
        result = (run or benchmark.run)(history, log_hours, now, periods)
    except Exception as exc:  # noqa: BLE001 - the bench must never stop a collector cycle
        state["bench_error"] = str(exc)
        _save_state(state)
        return
    elapsed = clock() - started
    if elapsed > BENCH_MAX_SECONDS:
        state["bench_slow"] = round(elapsed, 1)
        _save_state(state)
        return
    write_json_atomic(paths.benchmark_file(), result)
    stale = [state.pop("bench_error", None), state.pop("bench_slow", None)]
    if any(value is not None for value in stale):
        _save_state(state)


def _core_root() -> Path:
    """The folder this core runs from: ``src/`` and ``skills/`` sit below it (origin, clone or copy)."""
    return Path(__file__).resolve().parents[2]


def collect(force: bool = False, config: Optional[Config] = None, now: Optional[float] = None) -> str:
    """Run one collector cycle (started by launchd every 15 minutes).

    The usage per hour is kept last, however the cycle ends: it can take minutes.
    A forced run has a caller with a time limit and leaves a long backlog to the background.
    Returns a short description of what happened (for logs and tests).
    """
    config = config or load_config()
    current = now if now is not None else time.time()
    historycopy.heal(current)  # before anything reads the history or the state
    state: Dict[str, object] = read_json(paths.collector_state_file(), default={}) or {}
    for key in RETIRED_STATE_KEYS:
        state.pop(key, None)

    def poll() -> str:
        base = config.poll_base_minutes * 60
        interval = float(state.get("interval", base) or base)

        def finish(outcome: str, next_interval: float) -> str:
            next_interval = max(base, min(next_interval, config.poll_max_minutes * 60))
            state.update(interval=next_interval, next_poll_at=current + next_interval,
                         last_run=current, last_outcome=outcome)
            _save_state(state)
            _update_budget(load_snapshot(), current, config)
            _run_bench(state, current, config=config)
            return outcome

        # Before the "waiting" return, so it runs in every 15-minute cycle.
        try:
            from . import installer  # late: the statusline path does not need it

            installer.sync_fallback_copy(installer.layout(), _core_root())
        except Exception as exc:  # noqa: BLE001 - the copy is a fallback; collecting goes on, the log tells
            print(f"tokentempo: could not refresh the fallback copy: {safe_text(exc)}", file=sys.stderr)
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

    try:
        outcome = poll()
    except Exception:
        _harvest(current, backlog=not force)
        raise
    harvested = _harvest(current, backlog=not force)
    _bench_changed_periods(current, config)
    if harvested == "ok":
        _update_budget(load_snapshot(), current, config)  # what was just derived, not only the next run
    return outcome


def _bench_changed_periods(now: float, config: Config) -> None:
    """Gathering can change the periods after the run of the bench; its file counts for one list only."""
    # Read again: gathering writes its own notes into this file.
    state = read_json(paths.collector_state_file(), default={}) or {}
    if state.get("bench_periods", []) != benchmark.listed(effective_periods(config, now).converting):
        _run_bench(state, now, config=config)


def forget_names(config: Optional[Config] = None) -> "tuple[int, str]":
    """`collect --forget-names` as (exit code, output)."""
    config = config or load_config()
    t = Translator(detect_language(config.language))
    if config.collect_names:  # the next run would bring the names back
        return 1, t("forget.names_on")
    try:
        # One lock for all the files: a collection in between would copy names again or write over the copy.
        with locking.exclusive(paths.usage_lock_file()) as held:
            if not held:
                return 1, t("forget.busy")
            outcome = usagehours.forget_names()
            _drop_costs_cache(time.time())
            _drop_stale_temp_files(time.time())
            try:
                kept = historycopy.forget(outcome == "ok")
            except historycopy.CopyKept:
                raise
            except (OSError, sqlite3.Error) as exc:
                return 1, t("forget.copy_failed", error=safe_text(exc))
    except (OSError, sqlite3.Error) as exc:
        return 1, t("forget.failed", error=safe_text(exc))
    if kept:
        return 1, t("forget.damaged_kept")
    return 0, t(f"forget.{outcome}")


def _drop_costs_cache(now: float) -> None:
    """It holds names too, and with the costs off nothing would ever write it again.

    What takes its place tells a report that is still being read not to save its names (`costs_detail`).
    """
    cache = paths.costs_cache_file()
    cache.unlink(missing_ok=True)
    with contextlib.suppress(OSError):  # the names are gone either way
        write_json_atomic(cache, {"cleared_at": now})


def _drop_stale_temp_files(now: float) -> None:
    """What a killed write left behind may hold names; a younger file may belong to a writer at work."""
    for path in paths.data_dir().glob(TEMP_PREFIX + "*"):
        with contextlib.suppress(FileNotFoundError):
            if now - path.lstat().st_mtime > TEMP_STALE_SECONDS:
                path.unlink()


# ---------------------------------------------------------------- forecasts

def bootstrap(force: bool = False, now: Optional[float] = None) -> str:
    """Read the session logs now, however far behind; ``force`` reads all of them again.

    Returns "collected", "cached" (already done this hour), "no-session-logs", "unreachable" (the folder ``setup``
    noted cannot be listed), "busy" or "failed".
    """
    current = now if now is not None else time.time()
    outcome = _harvest(current, backlog=True, full=force)
    if outcome not in ("ok", "fresh"):
        return outcome
    if not paths.session_history_file().exists():
        return "no-session-logs"
    return "collected" if outcome == "ok" else "cached"


def unreachable_text(config: Optional[Config] = None) -> str:
    """What `bootstrap` says instead of the outcome "unreachable"."""
    t = Translator(detect_language((config or load_config()).language))
    return t("bootstrap.unreachable", path=safe_text(usagehours.unreachable_folder() or paths.claude_dir()))


def _harvest(now: float, backlog: bool, full: bool = False) -> str:
    snapshot = load_snapshot()
    outcome = usagehours.harvest(now, backlog=backlog, plan=snapshot.plan if snapshot else None, full=full)
    if outcome == "ok":
        historycopy.refresh()
    return outcome


# ---------------------------------------------------------------- statusline title

def _sym(status: str) -> str:
    return STATUS_SYMBOLS[status] + TEXT_VARIANT


def age_shown_after(config: Config) -> int:
    """Seconds after which a displayed value carries its age. The one place for this limit: the statusline
    reads it here and `json` hands it to the app."""
    return config.stale_after_minutes * 60 * 2


def menu_title(t: Translator, snapshot: Snapshot, config: Config, now: float) -> str:
    week, five, _ = build_forecasts(snapshot, now, config)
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
    return " · ".join(parts)


# ---------------------------------------------------------------- costs

COSTS_CACHE_SECONDS = 15 * 60
TEMP_STALE_SECONDS = 60  # a write takes milliseconds
COSTS_DETAIL_LIMIT = 50
BASIS_WEEK = "week"
BASIS_LAST_7_DAYS = "last_7_days"


WEEK_SECONDS = WEEK_HOURS * 3600


def detail_spans(now: float, period: Optional["tuple[float, float]"] = None
                 ) -> "tuple[tuple[float, float], Optional[tuple[float, float]], str]":
    """The half open spans `[start, end)` of the current and the previous week in `json`, and the ``basis`` of both.

    With the current ``period`` (from the start of the week) the previous week is the one right before its start;
    without, the current span is the last 7 days up to ``now`` and there is no previous one.
    """
    if period is None:
        return (now - WEEK_SECONDS, now), None, BASIS_LAST_7_DAYS
    return period, (period[0] - WEEK_SECONDS, period[0]), BASIS_WEEK


_COSTS_FIELDS = {"main", "subagent", "features", "roles", "total_weighted", "window_days",
                 "features_omitted_weighted", "roles_omitted_weighted"}  # an entry without the last two has 5 rows: rebuilt


def _resolved_folders(roots: List[Path]) -> List[str]:
    """The log folders that can be listed right now, as a cache entry names them: the others add nothing to a report,
    and it is computed again when one comes back. Encodable, or the file could not be written."""
    return sorted(encodable(str(root.resolve())) for root in roots if paths.listable(root))


def _cached_costs(saved: object, slot: str, key: Optional[float], folders: List[str], now: float,
                  max_age: Optional[float]) -> Optional[Dict[str, Any]]:
    """The cached entry (`saved_at`, `since`, `roots`, `data`) of ``slot`` if it is for the start ``key`` and the log
    ``folders``, not future-dated, not older than ``max_age``."""
    entry = saved.get(slot) if isinstance(saved, dict) else None
    if not (isinstance(entry, dict) and "since" in entry and entry["since"] == key
            and entry.get("roots") == folders
            and isinstance(entry.get("saved_at"), (int, float)) and isinstance(entry.get("data"), dict)):
        return None
    age = now - entry["saved_at"]
    data = entry["data"]
    if age < 0 or (max_age is not None and age >= max_age):
        return None
    if (_COSTS_FIELDS <= set(data) and isinstance(data["main"], dict) and isinstance(data["subagent"], dict)):
        return entry
    return None


def _data_folder() -> "Optional[tuple[int, int]]":
    """Which folder holds the data right now, without creating it; another one after a removal."""
    try:
        info = paths.data_path().stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino


def _detail_report(data: Dict[str, Any]) -> Dict[str, Any]:
    """The compact form of the app: ``COSTS_DETAIL_LIMIT`` rows per list, plus the weighted sum of the rows left out
    (summed from the full list before the cut, only here: `costs --json` and the MCP tool do not carry it)."""
    result = costs.limited(data, COSTS_DETAIL_LIMIT)
    for name in ("features", "roles"):
        result[f"{name}_omitted_weighted"] = round(sum(row["weighted"] for row in data[name][COSTS_DETAIL_LIMIT:]))
    return result


def costs_detail(now: float, period: Optional["tuple[float, float]"] = None
                 ) -> "tuple[Optional[Dict[str, object]], Optional[Dict[str, object]]]":
    """Compact costs reports for the app (fields `costs` and `costs_previous` of `json`): the current period and the
    seven days before its start. Reading the logs takes seconds, so both are cached.

    Without ``period`` the current report covers the last 7 days (`basis: last_7_days`) and there is no previous one;
    with one it covers the period and the previous week is ``[start - 7 d, start)`` (`basis: week`).
    ``costs-cache.json`` holds one entry per report with the start of its period as key, the same sums as
    `costs --json` (project, branch, role, tokens), no message text. The current report is valid for 15 minutes and
    only for the same start, so that after a reset the sums of the old week do not stay under the new heading; the
    rolling 7 days have no fixed start and are keyed by `null`. The previous week is complete and stays valid as
    long as its start is the same. An entry also names the resolved log folders that could be listed and counts for
    those only; nothing is saved if they changed while the logs were read, the report is only shown then. What is
    missing is read in one pass over the logs, from the earliest start of the missing reports; if only the current one
    is, that is the current week alone. A missing, damaged, future-dated or old-form cache (no `current` entry) is
    rebuilt; a failing rebuild gives no report. Nothing is saved either if the cache or the data folder changed while
    the logs were read: the names were forgotten or everything was removed meanwhile, or another run saved its report.
    """
    span, previous_span, basis = detail_spans(now, period)
    keys = {"current": None if period is None else period[0], "previous": previous_span[0] if previous_span else None}
    saved = read_json(paths.costs_cache_file(), default=None)
    folder = _data_folder()
    roots = sessionlogs.log_roots()
    folders = _resolved_folders(roots)
    entries = {"current": _cached_costs(saved, "current", keys["current"], folders, now, COSTS_CACHE_SECONDS),
               "previous": (_cached_costs(saved, "previous", keys["previous"], folders, now, None)
                            if previous_span else None)}
    rebuild = []
    for slot, wanted in (("current", span), ("previous", previous_span)):
        if wanted is None or entries[slot] is not None:
            continue
        try:
            costs.check_period(*wanted)
        except ValueError:
            continue  # an invalid period gives no report, the other one is still built
        rebuild.append((slot, wanted))
    if rebuild:
        try:
            reports = costs.report_periods([wanted for _, wanted in rebuild], now=now, roots=roots)
            for (slot, wanted), data in zip(rebuild, reports):
                data = _detail_report(data)
                data.update({"until": int(wanted[1]), "basis": basis})
                entries[slot] = {"saved_at": int(now), "since": keys[slot], "roots": folders, "data": data}
            # The folder first: naming the cache file would create a removed one again.
            if (_resolved_folders(sessionlogs.log_roots()) == folders and _data_folder() == folder
                    and read_json(paths.costs_cache_file(), default=None) == saved):
                write_json_atomic(paths.costs_cache_file(), entries)
        except (OSError, ValueError):
            return None, None
    current, previous = entries["current"], entries["previous"]
    return (current["data"] if current else None), (previous["data"] if previous else None)


def _add_projects(reports: "tuple", spans: "tuple", now: float, config: Config) -> None:
    """`projects` and `projects_omitted_weighted` in the cost reports of `json`.

    Added after the cache was written: they come from the usage per hour, which costs no time to read.
    """
    wanted = [None if report is None else span for report, span in zip(reports, spans)]
    if not any(wanted):
        return
    found = usagehours.project_usage(wanted, now, effective_periods(config, now).converting, config)
    for report, rows in zip(reports, found):
        if report is None:
            continue
        report["projects"] = None if rows is None else [
            {"project": None if name is None else safe_text(name), "weighted": round(weighted),
             "points": _json_number(points), "estimate": True}
            for name, weighted, points in rows[:COSTS_DETAIL_LIMIT]]
        report["projects_omitted_weighted"] = round(sum(row[1] for row in (rows or [])[COSTS_DETAIL_LIMIT:]))


def guard_stats_detail(now: float, period: Optional["tuple[float, float]"] = None) -> Optional[Dict[str, object]]:
    """Guard statistics for `json` over the same period as the costs; an invalid period gives no section."""
    try:
        span, _, basis = detail_spans(now, period)
        data = guardstats.report(now, period=span)
        data.update({"since": int(span[0]), "until": int(span[1]), "basis": basis})
    except (OSError, ValueError):
        return None
    return data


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
        "pace_avg_24h": _json_number(fc.pace_avg_24h), "pace_ratio": _json_number(fc.pace_ratio),
        "typical_now": _json_number(fc.typical_now),
        "typical_now_estimated": fc.typical_now_estimated, "typical_weeks": fc.typical_weeks,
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
        "metering": fc.metering_state,
        "percent_change": None, "tokens_per_point": None,  # the week only, filled by the caller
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
    result: Dict[str, object] = {"version": EXPORT_VERSION, "core_version": __version__, "now": int(current),
                                 "api_fallback": config.api_fallback,
                                 "collect_names": config.collect_names,
                                 "names_stored": usagehours.names_stored(),
                                 "detected_periods": config.detected_periods,
                                 "language": detect_language(config.language),
                                 "language_setting": config.language if config.language in LANGUAGE_VALUES else "auto",
                                 "snapshot": None, "week": None, "five": None, "rhythm": None,
                                 "guard_stats": None, "guard_stats_previous": None,
                                 "costs": None, "costs_previous": None}
    collector = read_json(paths.collector_state_file(), default={}) or {}
    result["collector"] = {k: collector.get(k) for k in ("last_run", "last_outcome", "next_poll_at")}
    if snapshot is not None:
        result["snapshot"] = {"observed_at": snapshot.observed_at, "source": snapshot.source, "plan": snapshot.plan,
                              "age_seconds": int(current - snapshot.observed_at),
                              "age_shown_after": age_shown_after(config)}
        week, five, rhythm_data = build_forecasts(snapshot, current, config)
        _update_budget(snapshot, current, config, forecasts=(week, five))
        if week:
            w = snapshot.windows[SEVEN_DAY]
            result["week"] = {**_forecast_dict(week, w.resets_at, w.starts_at),
                              "percent_change": usagehours.current_percent_change(config, w.starts_at, current),
                              "tokens_per_point": usagehours.current_tokens_per_point(config, w.resets_at)}
        if five:
            w = snapshot.windows[FIVE_HOUR]
            result["five"] = _forecast_dict(five, w.resets_at, w.starts_at)
        result["rhythm"] = _rhythm_output(rhythm_data)
    # Costs and guard count from the start of the week; without a week the last 7 days.
    period = (result["week"]["starts_at"], int(current)) if result["week"] else None  # type: ignore[index]
    previous = detail_spans(current, period)[1]
    result["guard_stats"] = guard_stats_detail(current, period)
    result["guard_stats_previous"] = guard_stats_detail(current, previous) if previous else None
    result["costs"], result["costs_previous"] = costs_detail(current, period) if costs else (None, None)
    _add_projects((result["costs"], result["costs_previous"]), (detail_spans(current, period)[0], previous),
                  current, config)
    return json.dumps(result, ensure_ascii=False)


def budget_json(config: Optional[Config] = None, now: Optional[float] = None) -> str:
    """budget.json for agents: the file if its observation is fresh, otherwise computed from the stored state."""
    config = config or load_config()
    current = now if now is not None else time.time()
    return json.dumps(budget.current_budget(load_snapshot(), current, config), ensure_ascii=False)


def rhythm_json(now: Optional[float] = None) -> str:
    """Weekly rhythm as in `tokentempo json` ("rhythm"), also without a snapshot; `null` without data."""
    return json.dumps(_rhythm_output(current_rhythm(now if now is not None else time.time())), ensure_ascii=False)


def benchmark_data(now: Optional[float] = None, config: Optional[Config] = None) -> Dict[str, object]:
    """The bench computed fresh from the stored samples and session history (no time limit)."""
    current = now if now is not None else time.time()
    history, log_hours = rhythm_inputs(current)
    return benchmark.run(history, log_hours, current, effective_periods(config, current).converting)


def benchmark_json(now: Optional[float] = None) -> str:
    return json.dumps(benchmark_data(now), ensure_ascii=False)


def benchmark_text(now: Optional[float] = None, config: Optional[Config] = None) -> str:
    config = config or load_config()
    return benchmark.format_table(benchmark_data(now, config), Translator(detect_language(config.language)))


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


def setup(origin: Optional[str] = None, no_statusline: bool = False, core_only: bool = False,
          dry_run: bool = False, home: Optional[Path] = None, guard: bool = False, mcp: bool = False,
          skill_link: bool = False, replace_collector: bool = False) -> "installer.Result":
    """`tokentempo setup`: the origin is where this core runs from, unless that is the copy itself."""
    from . import installer  # late: the statusline path does not need it

    options = installer.Options(no_statusline=no_statusline, core_only=core_only, dry_run=dry_run, guard=guard,
                                mcp=mcp, skill_link=skill_link, replace_collector=replace_collector)
    result = installer.setup(installer.setup_layout(home), options=options, origin=Path(origin) if origin else None,
                             running_core=_core_root())
    # Loading the config creates the data folder, which a dry run must not do.
    config = load_config() if paths.data_path(home).is_dir() else Config()
    if config.collect_names:
        result.lines.append(installer.info(Translator(detect_language(config.language))("setup.names")))
    return result


def teardown(purge: bool = False, dry_run: bool = False, home: Optional[Path] = None) -> "installer.Result":
    from . import installer  # late: the statusline path does not need it

    return installer.teardown(installer.layout(home), purge=purge, dry_run=dry_run)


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
    costs.check_days(days)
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
    week = build_forecasts(snapshot, current, config)[0] if snapshot else None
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


# ---------------------------------------------------------------- own entries

_GIVEN_TIME = re.compile(r"\d{4}-\d{2}-\d{2}([T ]\d{2}(:\d{2}(:\d{2})?)?)?(Z|[+-]\d{2}:\d{2})?")


def parse_time(text: str) -> Optional[int]:
    """A time as given on the command line, rounded to the full hour; None if it is no time.

    Local time unless it names an offset. Of an hour that comes twice the earlier one is meant, one that is
    skipped moves on by the skipped hour.
    """
    given = _GIVEN_TIME.fullmatch(text)
    if not given:
        return None
    if not given.group(1):  # else `fromisoformat` takes the sign of an offset after a date for the separator
        text = f"{text[:10]}T00:00{text[10:]}"
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
        return int((stamp + 1800) // 3600) * 3600
    except (ValueError, OverflowError, OSError):
        return None


def _local_time(stamp: int) -> str:
    """Local time in the form `parse_time` takes, with the offset only where it would name another hour."""
    text = time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))
    if parse_time(text) == stamp:
        return text
    offset = time.strftime("%z", time.localtime(stamp))
    return f"{text}{offset[:3]}:{offset[3:]}"


def _span_line(t: Translator, start: int, end: Optional[int], what: str) -> str:
    if end is None:
        return t("metering.since", start=_local_time(start), what=what)
    return t("metering.span", start=_local_time(start), end=_local_time(end), what=what)


def _entry_line(t: Translator, entry: ownentries.Entry) -> str:
    if entry.ignore:
        what = t("metering.ignore")
    else:
        factor = t.number(entry.factor, 2, trim=True)
        what = t("metering.lasting" if entry.end is None else "metering.factor", factor=factor)
    return _span_line(t, entry.start, entry.end, what)


def _detected_state(entry: Dict[str, Any], periods: metering.Periods, own: Sequence[metering.Period]) -> str:
    # First what is never converted: such a one can lie over a counted one.
    if entry["running"]:
        return "running"
    if entry["factor"] >= 1:
        return "dearer"
    if any(s.source == "detected" and s.start < entry["end"] and entry["start"] < s.end for s in periods.shown):
        return "counted"
    return "own" if metering.reaches(int(entry["start"]), int(entry["end"]), own) else "listed"


def metering_text(config: Optional[Config] = None, now: Optional[float] = None) -> str:
    """`metering`: the announced list, the own entries and the detected periods, each with what counts of it."""
    config = config or load_config()
    current = now if now is not None else time.time()
    t = Translator(detect_language(config.language))
    loaded = ownentries.load()
    entries = loaded or []
    own = ownentries.own_periods(entries)
    lines = [t("metering.intro"), "", t("metering.announced")]
    if not config.announced_periods:
        lines.append(t("metering.off"))
    else:
        lines += [_span_line(t, p.start, p.end, t("metering.factor", factor=t.number(p.factor, 2, trim=True)))
                  for p in metering.ANNOUNCED] or [t("metering.none")]
        if own:
            lines.append(t("metering.replaces"))
    lines += ["", t("metering.own")]
    if loaded is None:
        lines.append(t("metering.unreadable"))
    else:
        lines += [_entry_line(t, e) for e in entries] or [t("metering.none")]
    lines += ["", t("metering.detected")]
    if not config.detected_periods:
        lines.append(t("metering.off"))
        return "\n".join(lines)
    detected = changes.read_detected(read_json(paths.session_history_file()))
    periods = effective_periods(config, current)
    shown = changes.visible(detected, ownentries.muted(entries))
    for entry in detected:
        what = t("metering.factor", factor=t.number(entry["factor"], 2, trim=True))
        what += "  " + t(f"metering.state.{_detected_state(entry, periods, own)}")
        if entry not in shown:
            what += ", " + t("metering.muted")
        lines.append(_span_line(t, int(entry["start"]), int(entry["end"]), what))
    if not detected:
        lines.append(t("metering.none"))
    return "\n".join(lines)


def metering_add(start: str, end: Optional[str] = None, factor: Optional[str] = None, ignore: bool = False,
                 config: Optional[Config] = None) -> "tuple[int, str]":
    """`metering add` as (exit code, output); every refused call leaves the file as it is."""
    config = config or load_config()
    begin = parse_time(start)
    until = None if end is None else parse_time(end)
    if begin is None or (end is not None and until is None):
        return _refused(config, "time")
    number = None
    if factor is not None:
        try:
            number = float(factor.replace(",", "."))
        except ValueError:
            return _refused(config, "factor")
    if not ignore and number is None:
        return _refused(config, "no_factor")
    return _change_entries(config, "metering.added",
                           lambda: ownentries.add(ownentries.Entry(begin, until, number, ignore)))


def metering_remove(start: str, config: Optional[Config] = None) -> "tuple[int, str]":
    config = config or load_config()
    begin = parse_time(start)
    if begin is None:
        return _refused(config, "time")
    return _change_entries(config, "metering.removed", lambda: ownentries.remove(begin))


def _refused(config: Config, reason: str) -> "tuple[int, str]":
    return 1, Translator(detect_language(config.language))(f"metering.refused.{reason}")


def _apply_now(now: float) -> bool:
    """Search the stored usage again; False if that has to wait for the next collection."""
    try:
        return usagehours.refresh_changes(now) == "ok"
    except Exception as exc:  # noqa: BLE001 - what was changed is saved; the next collection applies it
        print(f"tokentempo: could not search the usage per hour: {safe_text(exc)}", file=sys.stderr)
        return False


def _change_entries(config: Config, done: str, change: Callable[[], ownentries.Entry]) -> "tuple[int, str]":
    """Change the file, then apply it at once to the findings, the bench and budget.json."""
    t = Translator(detect_language(config.language))
    try:
        entry = change()
    except ownentries.Refused as exc:
        return _refused(config, exc.reason)
    except OSError as exc:
        return 1, t("metering.failed", error=safe_text(exc))
    lines = [t(done), _entry_line(t, entry)]
    now = time.time()
    if paths.database_file().exists():
        if not _apply_now(now):
            lines.append(t("metering.later"))
        _bench_changed_periods(now, config)
    _update_budget(load_snapshot(), now, config)
    return 0, "\n".join(lines)


# ---------------------------------------------------------------- config

def set_config(key: str, value: str) -> str:
    config = load_config()
    if key not in config.to_dict():
        raise SystemExit(f"unknown setting: {key}")
    current = getattr(config, key)
    try:
        typed = parse_setting(key, value)
    except ValueError as exc:
        shown = safe_text(value)[:40]
        raise SystemExit(f"invalid value for {key}: {shown} ({exc} expected)") from None
    setattr(config, key, typed)
    _store_setting(config, key)
    if key == "announced_periods" and config.announced_periods != current:
        # The bench file of the other list is dropped on reading; budget.json would stand for up to 5 minutes.
        _update_budget(load_snapshot(), time.time(), config)
    later = ""
    if key == "detected_periods" and config.detected_periods != current and paths.database_file().exists():
        now = time.time()
        later = "" if _apply_now(now) else " (takes effect with the next collection)"
        _update_budget(load_snapshot(), now, config)
    return f"{key} = {getattr(config, key)}{later}"


def _store_setting(config: Config, key: str) -> None:
    """Change this one key in the file; whatever else is in there stays, also what this version does not know."""
    try:
        raw = read_raw_config()
    except ConfigError as exc:
        # The app cuts the text at 200 characters: no path in it.
        t = Translator(detect_language(config.language))
        raise SystemExit(t(f"config.refused.{exc.reason}", line=exc.line, column=exc.column)) from None
    raw[key] = getattr(config, key)
    write_json_atomic(paths.config_file(), raw)
