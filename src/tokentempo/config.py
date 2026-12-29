"""User configuration with safe defaults (zero config by design)."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, List, Optional, Tuple

from . import paths
from .jsonio import read_json, write_json_atomic

BAR_MODES = ("compact", "full")


# Allowed range (inclusive) for each float setting; out-of-range values fall back to the default.
FLOAT_RANGES: Dict[str, Tuple[float, float]] = {
    "agent_min_confidence": (0.0, 1.0),
    "agent_max_accuracy_error": (0.0, 100.0),
}

# Files where other local tools cache the usage-endpoint response (read only, never written).
# Empty by default; the user adds the cache of a statusline script that already queries the endpoint.
DEFAULT_SHARED_CACHES: Tuple[str, ...] = ()


@dataclass
class Config:
    # Local, free: reuse usage-endpoint responses that other statusline scripts already cached.
    shared_caches: List[str] = field(default_factory=lambda: list(DEFAULT_SHARED_CACHES))
    # Opt-in: query the undocumented OAuth usage endpoint when statusline data is stale.
    api_fallback: bool = False
    # With api_fallback on: also cross-check fresh statusline data every poll and keep the
    # higher value (the endpoint reports decimals, the statusline whole and slightly lagging numbers).
    api_crosscheck: bool = True
    # Statusline style: "compact" (usage -> forecast) or "full" (with time).
    bar_mode: str = "compact"
    # Statusline data older than this (minutes) counts as stale.
    stale_after_minutes: int = 30
    # Do not poll while the Mac has been idle for longer than this (minutes).
    idle_pause_minutes: int = 30
    # Base and maximum polling interval of the collector (minutes).
    poll_base_minutes: int = 15
    poll_max_minutes: int = 240
    # Optional previous statusline command whose output is shown instead of ours.
    chain_statusline_command: str = ""
    # UI language: "auto", "de" or "en".
    language: str = "auto"
    # Agent budget guard (PreToolUse hook on Agent): off switch without touching settings.json.
    agent_guard_enabled: bool = True
    # Ask before starting a subagent when the window is tight and this many subagents already run.
    agent_parallel_threshold: int = 2
    # Below this weekly forecast confidence, the budget does not influence model choice.
    agent_min_confidence: float = 0.5
    # Upgrades need a backtested accuracy of at most this many percentage points.
    agent_max_accuracy_error: float = 10.0
    # Count Anthropic's announced usage periods; off when one does not apply to this account.
    announced_periods: bool = True
    # Look for periods in which a percent brought more or fewer tokens than usual.
    detected_periods: bool = True
    # Keep names of folders, projects, branches, agent roles, skills and MCP servers in the usage per hour.
    collect_names: bool = True
    # Append a warning segment to the Claude Code statusline when the budget gets tight.
    statusline_warning: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def load_config() -> Config:
    """Load config.json, ignoring unknown keys and invalid values.

    One exception: where the file cannot say whether names are to be stored, they are not. This holds here and
    not only where they are stored, so that saving another setting does not write them back on.
    """
    path = paths.config_file()
    raw = read_json(path) if os.path.lexists(path) else {}
    config = Config()
    if not isinstance(raw, dict):
        config.collect_names = False
        return config
    if not isinstance(raw.get("collect_names", True), bool):
        config.collect_names = False
    for spec in fields(Config):
        if spec.name not in raw:
            continue
        value = raw[spec.name]
        default = getattr(config, spec.name)
        if isinstance(default, bool):
            if isinstance(value, bool):
                setattr(config, spec.name, value)
        elif isinstance(default, float):
            number = parse_float(spec.name, value)
            if number is not None:
                setattr(config, spec.name, number)
        elif isinstance(default, int):
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                setattr(config, spec.name, value)
        elif isinstance(default, list):
            if isinstance(value, list) and all(isinstance(item, str) for item in value):
                setattr(config, spec.name, value)
        elif isinstance(value, str):
            setattr(config, spec.name, value)
    if config.bar_mode not in BAR_MODES:
        config.bar_mode = "compact"
    return config


def parse_float(name: str, value: Any) -> Optional[float]:
    """Return value as float if it is a number inside the allowed range of `name`, else None."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    low, high = FLOAT_RANGES.get(name, (float("-inf"), float("inf")))
    return number if low <= number <= high else None


def save_config(config: Config) -> None:
    write_json_atomic(paths.config_file(), config.to_dict())
