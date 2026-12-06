"""File system locations used by tokentempo."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "tokentempo"


def data_dir() -> Path:
    """Return the per-user data directory, creating it if needed.

    Can be overridden with TOKENTEMPO_HOME (used by tests).
    """
    override = os.environ.get("TOKENTEMPO_HOME")
    if override:
        path = Path(override).expanduser()
    else:
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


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


def detail_file() -> Path:
    """Rendered detail view (HTML)."""
    return data_dir() / "detail.html"


def session_history_file() -> Path:
    """Hourly activity rebuilt from Claude Code session logs (cold start)."""
    return data_dir() / "session_history.json"


def pending_drop_file() -> Path:
    """Unconfirmed large drops (possible early resets) waiting for a second reading."""
    return data_dir() / "pending_drop.json"


def budget_file() -> Path:
    """Budget state for agents: tightness per window, decision flags (JSON)."""
    return data_dir() / "budget.json"


def pruefstand_file() -> Path:
    """Result of the daily bench: measured forecast errors (JSON)."""
    return data_dir() / "pruefstand.json"


def guard_log_file() -> Path:
    """Starts seen by the agent budget guard, one JSON object per line."""
    return data_dir() / "guard-log.jsonl"


def baseline_file() -> Path:
    """Model family shares before any agent steering, compared after 4 weeks (JSON)."""
    return data_dir() / "baseline.json"


def costs_cache_file() -> Path:
    """Compact costs report of the detail view, reused for a few minutes (JSON)."""
    return data_dir() / "costs-cache.json"
