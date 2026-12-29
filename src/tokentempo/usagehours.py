"""Keeps per hour what the tokens of the session logs were used for, in ``history.sqlite3``.

Claude Code deletes its logs after a while; what is not kept here is missing from every later evaluation.
Only counters and names are stored, raw and unweighted, never message text, prompts, tool input or session ids.
The names can be switched off (`collect_names`) and removed again.
What the forecast reads about the logs (`session_history.json`) is derived from here, with the periods found
in the stored usage, and what a percent brought (`percent_value.json`).
"""

from __future__ import annotations

import os
import re
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from . import changes, historycopy, locking, metering, ownentries, paths, sessionlogs
from .config import Config, load_config
from .forecast import HISTORY_DAYS
from .jsonio import read_json, safe_text, write_json_atomic
from .model import FIVE_HOUR, SEVEN_DAY
from .sessionlogs import unique_usage
from .store import RETENTION_DAYS, Store, is_damaged

HOUR = 3600
BACKLOG_LIMIT = 24 * HOUR  # a longer one takes minutes to read, which only a run without a time limit may do
NAME_LIMIT = 512
TEMP_FOLDER = "(temp)"
GIT_FILE_LIMIT = 4096
# `user_version` of a history whose names are deleted from its rows but maybe not from its bytes: only the rebuild
# of the file removes what earlier deletions left in free pages, and it can fail.
NAMES_PENDING = 1
_WORKTREE_LINE = re.compile(r"gitdir: (.+)/\.git/worktrees/[^/]+/?\s*$")

TEXT_COLUMNS = ("cwd", "project", "branch", "model", "effort", "speed", "agent", "skill", "mcp", "entrypoint")
NAME_COLUMNS = ("cwd", "project", "branch", "agent", "skill", "mcp")  # what `collect_names` off leaves out
_COLUMNS = ("hour", "cwd", "project", "branch", "model", "sidechain", "effort", "speed", "agent", "skill", "mcp",
            "entrypoint", "input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens",
            "thinking_tokens", "responses")
# Ten times the weighted sum, so that the comparison stays in whole numbers.
_WEIGHT_SQL = "10 * (input_tokens + output_tokens + cache_creation_tokens) + cache_read_tokens"

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS usage_hours (
    {", ".join(f"{c} INTEGER" for c in _COLUMNS)}
);
CREATE INDEX IF NOT EXISTS idx_usage_hours_hour ON usage_hours (hour);
CREATE TABLE IF NOT EXISTS names (id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS plans (observed_at INTEGER NOT NULL, plan TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS harvest (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    last_success  INTEGER NOT NULL,
    complete_from INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (start_at INTEGER NOT NULL, end_at INTEGER NOT NULL, factor REAL NOT NULL);
-- The log folders the last successful run read, resolved.
CREATE TABLE IF NOT EXISTS harvest_roots (path TEXT PRIMARY KEY);
-- The lasting own entries the findings were computed with.
CREATE TABLE IF NOT EXISTS finding_basis (start_at INTEGER NOT NULL, factor REAL NOT NULL);
"""

# (hour, cwd, branch, model, sidechain, effort, speed, agent, skill, mcp, entrypoint)
Key = Tuple[object, ...]
Sums = Dict[Key, List[int]]


class Places(NamedTuple):
    """The only folders whose content is looked at; a hanging network drive elsewhere would stop the run."""

    home: str
    temps: Tuple[str, ...]


def local_places() -> Places:
    home = os.path.normpath(str(Path.home()))
    temp = tempfile.gettempdir()
    temps = {"/tmp", "/private/tmp", "/var/folders", "/private/var/folders", temp, os.path.realpath(temp)}
    return Places(home, tuple(sorted(t for t in temps if os.path.isabs(t) and not _within(home, t))))


def _settings_file() -> Path:
    return paths.claude_dir() / "settings.json"


def harvest(now: float, backlog: bool, plan: Optional[str] = None, full: bool = False,
            roots: Optional[List[Path]] = None, places: Optional[Places] = None) -> str:
    """Add what the session logs show since the last success; ``full`` reads everything again, and so does
    a log folder the last success did not read.

    Returns "ok", "fresh" (already done this hour), "pending" (too far behind or a new folder, and no ``backlog``),
    "unreachable" (the folder ``setup`` noted cannot be listed: nothing is read or written),
    "busy" (another run holds a lock) or "failed" (noted in ``collector.json``); it never raises.
    """
    try:
        outcome = _run(now, backlog, plan, full, roots, places or local_places())
    except Exception as exc:  # noqa: BLE001 - keeping the history must never stop its caller
        print(f"tokentempo: could not keep the usage per hour: {safe_text(exc)}", file=sys.stderr)
        _note(safe_text(exc))
        return "failed"
    if outcome == "ok":
        _note(None)
    return outcome


def _note(error: Optional[str]) -> None:
    """Set or remove only the error in ``collector.json``, read afresh so that a concurrent run loses nothing."""
    try:
        state = read_json(paths.collector_state_file(), default={})
        state = state if isinstance(state, dict) else {}
        if error is None:
            if state.pop("bootstrap_error", None) is None:
                return
        else:
            state["bootstrap_error"] = _encodable(error)
        write_json_atomic(paths.collector_state_file(), state)
    except OSError:
        pass


def _run(now: float, backlog: bool, plan: Optional[str], full: bool, roots: Optional[List[Path]],
         places: Places) -> str:
    # Without its logs a percent would seem to bring far less, and a period would be found that never was.
    if unreachable_folder() is not None:
        return "unreachable"
    with locking.exclusive(paths.usage_lock_file()) as held:
        if not held:
            return "busy"
        with closing(_open()) as conn:
            row = conn.execute("SELECT last_success, complete_from FROM harvest").fetchone()
            if row is None:
                _refuse_over_the_copy()
            last, complete = row if row else (None, None)
            roots = roots if roots is not None else sessionlogs.log_roots()
            resolved = {_encodable(str(root.resolve())) for root in roots}
            # A folder the last success did not read may hold usage of any time, so everything is read again.
            added = last is not None and bool(
                resolved - {r[0] for r in conn.execute("SELECT path FROM harvest_roots")})
            if last is not None and not full and not (added and backlog) and last // HOUR == int(now) // HOUR:
                # A write that failed after the usage was stored is made up here, not only in the next hour.
                return refresh_changes(now) if _is_behind(conn, last) else "fresh"
            if not backlog and (last is None or added or now - last > BACKLOG_LIMIT):
                return "pending"
            bound = _ceil_hour(now - RETENTION_DAYS * 86400)
            if last is None or added or full:
                read_from = replace_from = bound
            else:
                # One hour earlier: a response written on several lines may cross into the next hour.
                read_from = max(last // HOUR * HOUR - HOUR, bound)
                replace_from = max(last // HOUR * HOUR, bound)
            stored = {r[0] for r in conn.execute(
                "SELECT text FROM names WHERE id IN (SELECT project FROM usage_hours)")}
            sums = _read(roots, read_from, replace_from, now)
            rows = _with_projects(sums, stored, places)
            complete = _complete_from(rows, None if added else last, complete, now)
            with locking.exclusive(paths.changes_lock_file()) as held_changes:
                if not held_changes:
                    return "busy"
                _write(conn, rows, plan, int(now), complete, resolved)
    # Only after the lock is given back: a second open of it would wait for itself.
    return refresh_changes(now)


def _refuse_over_the_copy() -> None:
    """For a history that never finished a collection: the healing is still due, and what would be written here
    would later replace the copy it needs."""
    if historycopy.usable_copy() is not False:
        raise sqlite3.OperationalError("the history is not restored from its copy yet, nothing was changed; "
                                       "the next run tries again")


def unreachable_folder() -> Optional[Path]:
    """The folder ``setup`` noted, if it cannot be listed right now."""
    folder = paths.remembered_claude_dir()
    return None if folder is None or paths.reachable(folder) else folder


def refresh_changes(now: float) -> str:
    """Write what is derived from the stored usage again, without reading any log.

    Returns "ok" or "busy" (another run is writing); database and file errors propagate, those of the
    search only after the hourly series is written.
    """
    with locking.exclusive(paths.changes_lock_file()) as held:
        if not held:
            return "busy"
        with closing(_open()) as conn:
            detected, failure = None, None
            try:
                detected = _search(conn, now)
            except Exception as exc:  # noqa: BLE001 - the forecast needs the series whatever the search does
                failure = exc
            written = _write_history(conn, now, detected)
            if written is not None:
                _write_values(conn, now, written)
            if failure is not None:
                raise failure
    return "ok"


def _is_behind(conn: sqlite3.Connection, last: int) -> bool:
    """Whether a derived file is older than the usage it is derived from."""
    if conn.execute("SELECT 1 FROM usage_hours LIMIT 1").fetchone() is None:
        return False
    try:    # own entries changed while the search could not run
        last = max(last, int(paths.metering_file().stat().st_mtime))
    except OSError:
        pass
    for path in (paths.session_history_file(), paths.percent_value_file()):
        saved = read_json(path)
        generated = saved.get("generated_at") if isinstance(saved, dict) else None
        if not isinstance(generated, (int, float)) or generated < last:
            return True
    return False


def _open() -> sqlite3.Connection:
    conn = Store(paths.database_file()).connect()
    conn.isolation_level = None  # the one transaction below is begun and ended by hand
    conn.executescript(SCHEMA)
    return conn


def _ceil_hour(ts: float) -> int:
    return -(int(-ts) // HOUR) * HOUR


def _encodable(text: str) -> str:
    """Lone surrogates, which neither SQLite nor the file system takes, become ``?``."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _read(roots: List[Path], read_from: int, replace_from: int, now: float) -> Sums:
    # Sorted: of two copies of a response the same one counts in every run.
    files = sorted(sessionlogs.iter_log_files(roots, read_from))
    sums: Sums = {}
    for entry in unique_usage(files, read_from, now):
        hour = entry.ts // HOUR * HOUR
        if hour < replace_from:
            continue
        texts = (entry.project, entry.branch, entry.model, entry.effort, entry.speed, entry.agent, entry.skill,
                 entry.mcp_server, entry.entrypoint)
        cwd, branch, model, effort, speed, agent, skill, mcp, entrypoint = (
            None if t is None else _encodable(t) for t in texts)
        key = (hour, cwd, branch, model, int(entry.sidechain), effort, speed, agent, skill, mcp, entrypoint)
        total = sums.setdefault(key, [0] * 6)
        for i, value in enumerate(entry.tokens[k] for k in sessionlogs.TOKEN_FIELDS):
            total[i] += value
        total[4] += entry.thinking
        total[5] += 1
    return sums


# ---------------------------------------------------------------- projects

def _within(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _main_repo(folder: str, info: os.stat_result) -> str:
    """For a worktree the repository it belongs to, else the folder itself (also a submodule)."""
    if not stat.S_ISREG(info.st_mode):
        return folder
    try:
        with open(os.path.join(folder, ".git"), "rb") as handle:
            lines = handle.read(GIT_FILE_LIMIT).decode("utf-8", "replace").splitlines()
    except OSError:
        return folder  # macOS may refuse background processes the content of a file
    match = _WORKTREE_LINE.match(lines[0]) if lines else None
    if match is None or "\0" in match.group(1):
        return folder
    return _encodable(os.path.normpath(os.path.join(folder, match.group(1))))


def _repository(folder: str, places: Places) -> Optional[str]:
    """The nearest folder upwards with ``.git``, without leaving the home and temp folders."""
    while any(_within(folder, root) for root in (places.home, *places.temps)):
        try:
            info = os.stat(os.path.join(folder, ".git"))
        except (OSError, ValueError):
            pass
        else:
            return folder if stat.S_ISDIR(info.st_mode) else _main_repo(folder, info)
        if folder == os.path.dirname(folder):
            break
        folder = os.path.dirname(folder)
    return None


def _hidden_in_home(folder: str, home: str) -> Optional[str]:
    if folder == home or not _within(folder, home):
        return None
    first = folder[len(home.rstrip("/")) + 1:].split("/")[0]
    return os.path.join(home, first) if first.startswith(".") else None


def _projects(cwds: Iterable[str], stored: Set[str], places: Places) -> Dict[str, Tuple[str, str]]:
    """For every working directory what is stored as folder and as project."""
    found: Dict[str, str] = {}
    gone: List[str] = []
    norms = {cwd: os.path.normpath(cwd) for cwd in cwds}
    for cwd, folder in norms.items():
        if not os.path.isabs(folder) or not any(_within(folder, r) for r in (places.home, *places.temps)):
            found[cwd] = cwd
        elif os.path.isdir(folder):
            found[cwd] = _repository(folder, places) or _hidden_in_home(folder, places.home) or cwd
        else:
            gone.append(cwd)
    # Deleted folders last, so that every project of this run is known to them, whatever was read first.
    # Home contains nearly everything, so it takes in no deleted folder.
    known = [p for p in {*found.values(), *stored} if p != TEMP_FOLDER and not _within(places.home, p)]
    for cwd in gone:
        folder = norms[cwd]
        around = [p for p in known if _within(folder, p) or folder.startswith(p + ".worktrees/")]
        found[cwd] = max(around, key=len) if around else _hidden_in_home(folder, places.home) or cwd

    def public(path: str) -> str:
        # Temp paths carry session ids.
        return TEMP_FOLDER if any(_within(os.path.normpath(path), t) for t in places.temps) else path

    return {cwd: (public(cwd), public(project)) for cwd, project in found.items()}


def _with_projects(sums: Sums, stored: Set[str], places: Places) -> Sums:
    """The sums keyed as the columns are stored, with the project beside the folder and names cut short."""
    projects = _projects(dict.fromkeys(key[1] for key in sums if key[1] is not None), stored, places)
    rows: Sums = {}
    for (hour, cwd, *rest), values in sums.items():
        folder, project = projects[cwd] if cwd is not None else (None, None)
        key = tuple(v[:NAME_LIMIT] if isinstance(v, str) else v for v in (hour, folder, project, *rest))
        _add(rows, key, values)
    return rows


def _add(rows: Sums, key: Key, values: List[int]) -> None:
    total = rows.setdefault(key, [0] * len(values))
    for i, value in enumerate(values):
        total[i] += value


def _without_names(rows: Sums) -> Sums:
    """Rows that differ in names only become one."""
    bare: Sums = {}
    for key, values in rows.items():
        _add(bare, tuple(None if column in NAME_COLUMNS else v for column, v in zip(_COLUMNS, key)), values)
    return bare


# ---------------------------------------------------------------- writing

def _complete_from(rows: Sums, last: Optional[int], complete: Optional[int], now: float) -> int:
    """The first hour from which on all logs were certainly still there."""
    days = sessionlogs.configured_retention_days(read_json(_settings_file()))
    if days is None:
        days = sessionlogs.CLAUDE_CODE_RETENTION_DAYS
    kept_since = _ceil_hour(now - days * 86400)
    if last is None:
        first = min((key[0] for key in rows), default=int(now) // HOUR * HOUR)
        return max(first, kept_since)
    return kept_since if now - last > days * 86400 else complete


def _write(conn: sqlite3.Connection, rows: Sums, plan: Optional[str], now: int, complete: int,
           roots: Set[str]) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Read only here: reading the logs takes minutes, and a switch turned off meanwhile must still hold.
        if not load_config().collect_names:
            rows = _without_names(rows)
        _replace_hours(conn, rows)
        if plan:
            name = _encodable(plan)[:NAME_LIMIT]
            previous = conn.execute("SELECT plan FROM plans ORDER BY observed_at DESC, rowid DESC LIMIT 1").fetchone()
            if previous is None or previous[0] != name:
                conn.execute("INSERT INTO plans (observed_at, plan) VALUES (?, ?)", (now, name))
        _prune(conn, now)
        conn.execute("INSERT OR REPLACE INTO harvest (id, last_success, complete_from) VALUES (1, ?, ?)",
                     (now, complete))
        # Replaced, not added to: a folder missing in a run that moves the mark on is new when it comes back.
        conn.execute("DELETE FROM harvest_roots")
        conn.executemany("INSERT INTO harvest_roots (path) VALUES (?)", [(root,) for root in sorted(roots)])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _replace_hours(conn: sqlite3.Connection, rows: Sums) -> None:
    """Replace an hour as a whole, and only if it has not shrunk: its logs may be deleted in the meantime.

    Not the larger value per row: one response can be in two logs with different branches and would count twice.
    """
    hours: Dict[int, List[Tuple[Key, List[int]]]] = {}
    for key, values in rows.items():
        hours.setdefault(key[0], []).append((key, values))
    ids: Dict[str, int] = {}

    def number(text: object) -> object:
        if not isinstance(text, str):
            return text
        if text not in ids:
            conn.execute("INSERT OR IGNORE INTO names (text) VALUES (?)", (text,))
            ids[text] = conn.execute("SELECT id FROM names WHERE text = ?", (text,)).fetchone()[0]
        return ids[text]

    insert = f"INSERT INTO usage_hours ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))})"
    for hour, found in hours.items():
        old = conn.execute(f"SELECT COALESCE(SUM({_WEIGHT_SQL}), 0) FROM usage_hours WHERE hour = ?",
                           (hour,)).fetchone()[0]
        if sum(10 * (v[0] + v[1] + v[2]) + v[3] for _, v in found) < old:
            continue
        conn.execute("DELETE FROM usage_hours WHERE hour = ?", (hour,))
        conn.executemany(insert, [[number(v) for v in key] + values for key, values in found])


def _prune(conn: sqlite3.Connection, now: int) -> None:
    cutoff = now - RETENTION_DAYS * 86400
    conn.execute("DELETE FROM usage_hours WHERE hour < ?", (cutoff,))
    # The latest plan stays however old it is, or the next run stores it again as a change that never happened.
    conn.execute("DELETE FROM plans WHERE observed_at < ? AND rowid NOT IN "
                 "(SELECT rowid FROM plans ORDER BY observed_at DESC, rowid DESC LIMIT 1)", (cutoff,))
    _drop_unused_names(conn)


def _drop_unused_names(conn: sqlite3.Connection) -> None:
    used = " UNION ".join(f"SELECT {c} FROM usage_hours WHERE {c} IS NOT NULL" for c in TEXT_COLUMNS)
    conn.execute(f"DELETE FROM names WHERE id NOT IN ({used})")


# ---------------------------------------------------------------- hourly series

def _saved_hours(saved: object) -> Dict[int, float]:
    """The hours of an earlier series; nothing from a file of another shape."""
    try:
        first = int(saved["start_hour"])  # type: ignore[index]
        return {first + i: float(v) for i, v in enumerate(saved["values"])}  # type: ignore[index]
    except (KeyError, TypeError, ValueError, OverflowError):
        return {}


def _write_history(conn: sqlite3.Connection, now: float,
                   detected: Optional[List[Dict[str, object]]]) -> Optional[List[Dict[str, object]]]:
    """``session_history.json``: the weighted tokens of every hour of the last weeks, in hours since the epoch,
    and the detected periods; ``None`` keeps those of the file. Returns the periods written, None without a write."""
    if conn.execute("SELECT 1 FROM usage_hours LIMIT 1").fetchone() is None:
        return None  # an empty table says nothing, an older file still does
    complete = conn.execute("SELECT complete_from FROM harvest").fetchone()[0] // HOUR
    current = int(now) // HOUR
    since = int(now - sessionlogs.HISTORY_WEEKS * 7 * 86400) // HOUR
    saved = read_json(paths.session_history_file())
    # Before the logs are complete an older file may know more, built from logs that are gone since. The first row
    # of the table is no such bound: a resumed session carries entries from months ago.
    values = {hour: value for hour, value in _saved_hours(saved).items()
              if since <= hour < complete}
    for stored, weighted in conn.execute(
            f"SELECT hour, SUM({_WEIGHT_SQL}) FROM usage_hours WHERE hour >= ? GROUP BY hour", (since * HOUR,)):
        hour = stored // HOUR
        values[hour] = max(weighted / 10, values.get(hour, 0.0))
    start = min((hour for hour, value in values.items() if value > 0 and hour <= current), default=current)
    detected = changes.read_detected(saved if detected is None else {"detected": detected})
    write_json_atomic(paths.session_history_file(), {
        "generated_at": int(now), "start_hour": start,
        "values": [round(values.get(hour, 0.0), 1) for hour in range(start, current + 1)],
        "detected": detected})
    return detected


# ---------------------------------------------------------------- what a percent brought

def _write_values(conn: sqlite3.Connection, now: float, detected: List[Dict[str, object]]) -> None:
    complete = conn.execute("SELECT complete_from FROM harvest").fetchone()[0]
    since = _search_since(now)
    store = Store(paths.database_file())
    values = changes.percent_values(store.samples(SEVEN_DAY, since), store.samples(FIVE_HOUR, since),
                                    _tokens(conn, since), complete,
                                    changes.visible(detected, ownentries.muted(ownentries.load() or [])), now)
    write_json_atomic(paths.percent_value_file(), {"generated_at": int(now), **values})


def current_percent_change(config: Config, week_start: float, now: float) -> Optional[Dict[str, object]]:
    if not config.detected_periods:  # the file may not have been written again yet
        return None
    detected = changes.read_detected(read_json(paths.session_history_file()))
    return changes.percent_change(changes.visible(detected, ownentries.muted(ownentries.load() or [])), week_start, now)


def current_tokens_per_point(config: Config, reset: float) -> Optional[Dict[str, object]]:
    values = changes.read_values(read_json(paths.percent_value_file()), reset)
    if values is not None and not config.detected_periods:
        for row in values["weeks"]:
            row["changed"] = None
    return values


# ---------------------------------------------------------------- points per project

ProjectRow = Tuple[Optional[str], float, Optional[float]]  # (project, weighted tokens, points)


def project_usage(spans: Sequence[Optional[Tuple[float, float]]], now: float, periods: Sequence[metering.Period],
                  config: Config) -> List[Optional[List[ProjectRow]]]:
    """For every span of a week the weighted tokens and points of each project, the largest first; never raises.

    `weighted` counts everything stored in the span. The points are shared out over the measured hours without
    fast mode, cut where `periods` or a detected period begins or ends. A span without any project name gives
    None, as does every span if the history cannot be read.
    """
    try:
        return _project_usage(spans, now, periods, config)
    except Exception as exc:  # noqa: BLE001 - an estimate on the side must never stop `json`
        print(f"tokentempo: could not read the usage per project: {safe_text(exc)}", file=sys.stderr)
        return [None] * len(spans)


def _project_usage(spans: Sequence[Optional[Tuple[float, float]]], now: float, periods: Sequence[metering.Period],
                   config: Config) -> List[Optional[List[ProjectRow]]]:
    result: List[Optional[List[ProjectRow]]] = [None] * len(spans)
    path = paths.database_file()
    if not path.exists():
        return result
    hours: List[Optional[range]] = []
    for span in spans:
        if span is None:
            hours.append(None)
            continue
        begin = metering.first_hour(int(span[0]))
        # The running week reaches the running hour, the one before ends where the next begins.
        end = metering.first_hour(int(span[1])) if span[1] < int(now) else int(now) // HOUR + 1
        hours.append(range(begin, end))
    # Read only and with a short wait: the interface is waiting for `json`.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
        # The statusline creates the file; the table is only there once the logs have been gathered.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'harvest'").fetchone() is None:
            return result
        row = conn.execute("SELECT complete_from FROM harvest").fetchone()
        if row is None:
            return result
        stored = [None if wanted is None else conn.execute(
            f"SELECT hour, (SELECT text FROM names WHERE id = project), SUM({_WEIGHT_SQL}), "
            f"SUM(CASE WHEN COALESCE(speed, -1) IN (SELECT id FROM names WHERE text = 'fast') THEN 0 "
            f"ELSE {_WEIGHT_SQL} END) FROM usage_hours WHERE hour >= ? AND hour < ? GROUP BY hour, project",
            (wanted.start * HOUR, wanted.stop * HOUR)).fetchall() for wanted in hours]
    since = _search_since(now)
    store = Store(path)
    first, gains, _ = changes.measured_hours(store.samples(SEVEN_DAY, since), store.samples(FIVE_HOUR, since), [],
                                             row[0], now)
    bounds = [edge // HOUR for period in periods for edge in (period.start, period.end)]
    if config.detected_periods:
        for entry in changes.read_detected(read_json(paths.session_history_file())):
            bounds += [int(entry["start"] // HOUR), -int(-entry["end"] // HOUR)]  # type: ignore[operator]
    for i, (wanted, rows) in enumerate(zip(hours, stored)):
        if wanted is None or all(name is None for _, name, _, _ in rows):
            continue
        weighted: Dict[Optional[str], float] = {}
        for _, name, amount, _ in rows:
            weighted[name] = weighted.get(name, 0.0) + amount / 10
        points = changes.project_points(first, gains, [(hour // HOUR, name, slow / 10) for hour, name, _, slow in rows],
                                        wanted, bounds)
        result[i] = [(name, amount, None if points is None else points.get(name, 0.0))
                     for name, amount in sorted(weighted.items(), key=lambda item: (-item[1], str(item[0])))]
    return result


# ---------------------------------------------------------------- detected periods

def _search_since(now: float) -> int:
    # A week more than is searched, so that the oldest week has its first measurement.
    return int(now - (HISTORY_DAYS + 7) * 86400)


def _tokens(conn: sqlite3.Connection, since: int) -> List[Tuple[int, Optional[str], float]]:
    """(epoch hour, model, weighted tokens) from `since` on, without fast mode.

    Fast mode is paid from credits only: its tokens cost no percent.
    """
    return [(hour // HOUR, model, weighted / 10) for hour, model, weighted in conn.execute(
        f"SELECT hour, (SELECT text FROM names WHERE id = model), SUM({_WEIGHT_SQL}) FROM usage_hours "
        "WHERE hour >= ? AND COALESCE(speed, -1) NOT IN (SELECT id FROM names WHERE text = 'fast') "
        "GROUP BY hour, model", (since,))]


def _search(conn: sqlite3.Connection, now: float) -> List[Dict[str, object]]:
    """Search the stored usage, keep the findings to hold on to and return all that hold now.

    Switched off, nothing is searched and the held findings stay as they are. With a damaged file of own
    entries they stay too: what is found without the entries must not be held.
    """
    row = conn.execute("SELECT complete_from FROM harvest").fetchone()
    if row is None or not load_config().detected_periods:
        return []
    since = _search_since(now)
    store = Store(paths.database_file())
    entries = ownentries.load()
    readable, entries = entries is not None, entries or []
    left_out = [(e.start, e.end) for e in entries if e.end is not None]
    lasting = ownentries.lasting(entries)
    own = ownentries.own_periods(entries)
    tokens = _tokens(conn, since)
    now_hour = int(now) // HOUR
    first, gains, spent = changes.measured_hours(store.samples(SEVEN_DAY, since), store.samples(FIVE_HOUR, since),
                                                 tokens, row[0], now, excluded=left_out, lasting=lasting)
    stored = [changes.Finding(start // HOUR, end // HOUR, factor) for start, end, factor in
              conn.execute("SELECT start_at, end_at, factor FROM findings ORDER BY start_at")]
    held = stored
    changed: Set[Tuple[int, float]] = set()
    if readable:
        # A lasting entry added or removed changes what was measured from its start on: search that anew.
        changed = set(conn.execute("SELECT start_at, factor FROM finding_basis")) ^ set(lasting)
        if changed:
            earliest = min(start for start, _ in changed)
            held = [k for k in stored if k.end * HOUR <= earliest]
    newest_left_out = max((hour + 1 for hour, _, amount in tokens if amount and hour < now_hour
                           and any(start <= hour * HOUR < end for start, end in left_out)), default=0)
    listed, kept = changes.update(first, gains, spent, now_hour, held, own=own, muted=ownentries.muted(entries),
                                  newest_left_out=newest_left_out)
    if readable and (kept != stored or changed):
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM findings")
            conn.executemany("INSERT INTO findings (start_at, end_at, factor) VALUES (?, ?, ?)",
                             [(k.start * HOUR, k.end * HOUR, k.factor) for k in kept])
            conn.execute("DELETE FROM finding_basis")
            conn.executemany("INSERT INTO finding_basis (start_at, factor) VALUES (?, ?)", lasting)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return changes.as_detected(listed)


# ---------------------------------------------------------------- forgetting

def names_stored() -> Optional[bool]:
    """Whether a file of the history may still hold names; None if the history cannot be read. Never raises."""
    try:
        readable, damaged = historycopy.name_files()
        if any(path.exists() for path in damaged):
            return True
        for path in readable:
            try:
                if _holds_names(path):
                    return True
            except sqlite3.Error:
                return True  # what cannot be looked into may hold them
        return _holds_names(paths.database_file())  # last: the others count whatever state it is in
    except Exception as exc:  # noqa: BLE001 - a flag on the side must never stop `json`
        print(f"tokentempo: could not read the names in the history: {safe_text(exc)}", file=sys.stderr)
        return None


def _holds_names(path: Path) -> bool:
    if not path.exists():
        return False
    # Read only and with a short wait: the interface is waiting for `json`.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
        if conn.execute("PRAGMA user_version").fetchone()[0] == NAMES_PENDING:
            return True
        # The statusline creates the history; the table is only there once the logs have been gathered.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'usage_hours'").fetchone() is None:
            return False
        named = " OR ".join(f"{c} IS NOT NULL" for c in NAME_COLUMNS)
        return conn.execute(f"SELECT 1 FROM usage_hours WHERE {named} LIMIT 1").fetchone() is not None


def forget_names() -> str:
    """Remove the stored names from the rows and from the bytes of the file; the sums stay.

    Returns "ok", "none" (there is no history) or "busy" (the logs are being read); database errors propagate,
    also for a history that first has to be healed.
    """
    history = paths.database_file()
    with locking.exclusive(paths.usage_lock_file()) as held:
        if not held:
            return "busy"
        # A rebuild can turn a damaged file into a whole one that lacks values, which would then replace the copy.
        if is_damaged(history):
            raise sqlite3.DatabaseError("the history is damaged and could not be restored")
        if not history.exists():
            _refuse_over_the_copy()
            return "none"
        with closing(_open()) as conn:
            if conn.execute("SELECT 1 FROM harvest").fetchone() is None:
                _refuse_over_the_copy()
            grouped = [c for c in _COLUMNS[:12] if c not in NAME_COLUMNS]
            fields = [f"NULL AS {c}" if c in NAME_COLUMNS else c if c in grouped else f"SUM({c}) AS {c}"
                      for c in _COLUMNS]
            # Overwrites what is deleted from here on, so that a failing rebuild leaves none of these names.
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(f"CREATE TEMP TABLE bare AS SELECT {', '.join(fields)} FROM usage_hours "
                             f"GROUP BY {', '.join('usage_hours.' + c for c in grouped)}")
                conn.execute("DELETE FROM usage_hours")
                conn.execute("INSERT INTO usage_hours SELECT * FROM bare")
                _drop_unused_names(conn)
                # Deleting single rows leaves copies in pages that stay in use; emptying the table overwrites them all.
                conn.execute("CREATE TEMP TABLE kept AS SELECT * FROM names")
                conn.execute("DELETE FROM names")
                conn.execute("INSERT INTO names SELECT * FROM kept")
                conn.execute(f"PRAGMA user_version = {NAMES_PENDING}")
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            # Deleted values stay in free pages until the file is rebuilt. Also without any name left,
            # so that a run after a failed VACUUM finishes the job.
            conn.execute("VACUUM")
            conn.execute("PRAGMA user_version = 0")
    return "ok"
