"""File system locations used by tokentempo."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from .jsonio import read_json

APP_NAME = "tokentempo"
# The key of the install record that holds Claude Code's folder as ``setup`` last saw it in CLAUDE_CONFIG_DIR.
CLAUDE_DIR_KEY = "claude_config_dir"


def data_path(home: Optional[Path] = None) -> Path:
    """The per-user data directory without creating it (setup and teardown plan with it).

    Can be overridden with TOKENTEMPO_HOME (used by tests).
    """
    override = os.environ.get("TOKENTEMPO_HOME")
    if override:
        return Path(override).expanduser()
    return (home if home is not None else Path.home()) / "Library" / "Application Support" / APP_NAME


def data_dir() -> Path:
    """Return the per-user data directory, creating it if needed."""
    path = data_path()
    path.mkdir(parents=True, exist_ok=True)
    return path


def env_claude_dir() -> Optional[Path]:
    """CLAUDE_CONFIG_DIR of this process as an absolute path, None if unset."""
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(os.path.abspath(os.path.expanduser(value))) if value else None


def remembered_claude_dir(home: Optional[Path] = None) -> Optional[Path]:
    """The folder ``setup`` noted in the install record; None without a record or a usable value in it."""
    record = read_json(data_path(home) / "install.json", default=None)
    value = record.get(CLAUDE_DIR_KEY) if isinstance(record, dict) else None
    return Path(value) if isinstance(value, str) and os.path.isabs(value) and "\0" not in value else None


def claude_dir(home: Optional[Path] = None) -> Path:
    """Claude Code's configuration folder: the one ``setup`` noted, else CLAUDE_CONFIG_DIR, else ``~/.claude``.

    The noted one goes first: the app, launchd and other terminals see the variable not at all or with another value.
    """
    return (remembered_claude_dir(home) or env_claude_dir()
            or (home if home is not None else Path.home()) / ".claude")


def needs_variable(folder: Path, home: Path) -> bool:
    """Whether Claude Code reaches ``folder`` only with CLAUDE_CONFIG_DIR set to it.

    For the default folder the variable moves ``.claude.json`` from the home into the folder. That file together with
    the variable shows that the sessions run with it; the variable alone is also the way back to the default.
    """
    default = home / ".claude"
    return folder != default or (env_claude_dir() == default and (default / ".claude.json").is_file())


def claude_json_file(folder: Path, home: Path) -> Path:
    """The one file with the servers of ``claude mcp --scope user`` that the sessions of ``folder`` read.

    With CLAUDE_CONFIG_DIR ``claude`` does not look into the home, without it not into the folder.
    """
    return (folder if needs_variable(folder, home) else home) / ".claude.json"


def _list(folder: Path) -> None:
    with os.scandir(folder) as entries:
        next(entries, None)


def listable(folder: Path) -> bool:
    """Whether the entries of a folder can be listed; macOS may refuse that although the folder is there."""
    try:
        _list(folder)
    except OSError:
        return False
    return True


def reachable(folder: Path) -> bool:
    """Whether a configuration folder, and its ``projects`` where there is one, can be listed.

    macOS may refuse a background process the listing of an external drive, so being there is not enough.
    """
    try:
        _list(folder)
        try:
            _list(folder / "projects")
        except FileNotFoundError:
            pass  # no session yet
    except OSError:
        return False
    return True


def state_file() -> Path:
    """Latest known usage snapshot (JSON)."""
    return data_dir() / "state.json"


def collector_state_file() -> Path:
    """Polling/backoff bookkeeping of the collector (JSON)."""
    return data_dir() / "collector.json"


def config_file() -> Path:
    """User configuration (JSON, optional)."""
    return data_dir() / "config.json"


def database_file() -> Path:
    """Usage history (SQLite)."""
    return data_dir() / "history.sqlite3"


def history_copy_file() -> Path:
    """Copy of the history after a collection, to restore it from."""
    return data_dir() / "history-copy.sqlite3"


def history_damaged_file() -> Path:
    """The last history found damaged, set aside."""
    return data_dir() / "history-damaged.sqlite3"


def usage_lock_file() -> Path:
    """Held while the session logs are read into the usage per hour."""
    return data_dir() / "usage.lock"


def changes_lock_file() -> Path:
    """Held while the usage per hour is written."""
    return data_dir() / "changes.lock"


def metering_file() -> Path:
    """The user's own periods (JSON, only there after `metering add`)."""
    return data_dir() / "metering.json"


def metering_lock_file() -> Path:
    """Held while the own periods are changed."""
    return data_dir() / "metering.lock"


def session_history_file() -> Path:
    """Hourly activity rebuilt from Claude Code session logs (cold start)."""
    return data_dir() / "session_history.json"


def percent_value_file() -> Path:
    """What a percent of the week limit brought, derived from the usage per hour (JSON)."""
    return data_dir() / "percent_value.json"


def pending_drop_file() -> Path:
    """Unconfirmed large drops (possible early resets) waiting for a second reading."""
    return data_dir() / "pending_drop.json"


def budget_file() -> Path:
    """Budget state for agents: tightness per window, decision flags (JSON)."""
    return data_dir() / "budget.json"


def benchmark_file() -> Path:
    """Result of the daily bench: measured forecast errors (JSON)."""
    return data_dir() / "benchmark.json"


def guard_log_file() -> Path:
    """Starts seen by the agent budget guard, one JSON object per line."""
    return data_dir() / "guard-log.jsonl"


def baseline_file() -> Path:
    """Model family shares before any agent steering, compared after 4 weeks (JSON)."""
    return data_dir() / "baseline.json"


def costs_cache_file() -> Path:
    """Compact costs report of the app, reused for a few minutes (JSON)."""
    return data_dir() / "costs-cache.json"
