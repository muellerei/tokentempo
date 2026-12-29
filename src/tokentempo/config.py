"""User configuration with safe defaults (zero config by design)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import paths
from .i18n import STRINGS

BAR_MODES = ("compact", "full")
LANGUAGE_VALUES = ("auto", *STRINGS)
# The settings whose text is one of a fixed set; any other text setting takes every string.
TEXT_VALUES: Dict[str, Tuple[str, ...]] = {"bar_mode": BAR_MODES, "language": LANGUAGE_VALUES}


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


class ConfigError(ValueError):
    """config.json is there but cannot be used.

    ``reason``: ``damaged`` (no JSON, with ``line`` and ``column``), ``no_object`` (empty or another JSON value) or
    ``unreadable`` (rights, a folder, a link into nowhere, no UTF-8, nested too deeply).
    """

    def __init__(self, reason: str, line: int = 0, column: int = 0) -> None:
        super().__init__(f"{reason} (line {line}, column {column})" if line else reason)
        self.reason, self.line, self.column = reason, line, column


def read_raw_config(path: Optional[Path] = None) -> Dict[str, Any]:
    """The object in config.json as it is, ``{}`` for a missing file. Every writer and check reads through this."""
    path = path or paths.config_file()
    if not os.path.lexists(path):
        return {}
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text) if text.strip() else None
    except json.JSONDecodeError as exc:
        raise ConfigError("damaged", exc.lineno, exc.colno) from None
    except (OSError, ValueError, RecursionError):
        raise ConfigError("unreadable") from None
    if not isinstance(data, dict):
        raise ConfigError("no_object")
    return data


def valid_value(name: str, value: Any) -> Any:
    """``value`` as the setting ``name`` takes it from the file, None when it is dropped."""
    default = getattr(Config(), name)
    if isinstance(default, bool):
        return value if isinstance(value, bool) else None
    if isinstance(default, float):
        return parse_float(name, value)
    if isinstance(default, int):
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None
    if isinstance(default, list):
        return value if isinstance(value, list) and all(isinstance(item, str) for item in value) else None
    allowed = TEXT_VALUES.get(name)
    return value if isinstance(value, str) and (allowed is None or value in allowed) else None


# A switch takes these words only: a mistyped "on" must not switch it off.
SWITCH_WORDS = {"on": True, "true": True, "yes": True, "1": True, "off": False, "false": False, "no": False, "0": False}


def _typed_value(current: Any, text: str) -> Any:
    """``text`` as the type of ``current``; what does not convert stays text, which ``valid_value`` drops."""
    if isinstance(current, bool):
        return SWITCH_WORDS.get(text.lower(), text)
    if isinstance(current, int):
        try:
            return int(text)
        except ValueError:
            return text
    if isinstance(current, list):
        items = [item.strip() for item in text.split(",") if item.strip()]
        return [] if items == ["none"] else items
    return text  # a float is parsed by valid_value itself


def _expected(key: str, current: Any) -> str:
    """What the setting takes, for the refusal; lists and free text are never refused."""
    if isinstance(current, bool):
        return "on or off"
    if isinstance(current, float):
        low, high = FLOAT_RANGES[key]
        return f"number from {low:g} to {high:g}"
    if isinstance(current, int):
        return "positive whole number"
    return f"one of {', '.join(TEXT_VALUES[key])}"


def parse_setting(key: str, text: str) -> Any:
    """``text`` as the value of the setting ``key``; a ``ValueError`` says what is expected instead."""
    default = getattr(Config(), key)
    value = valid_value(key, _typed_value(default, text))
    if value is None:
        raise ValueError(_expected(key, default))
    return value


def load_config() -> Config:
    """Load config.json, ignoring unknown keys and invalid values; never raises.

    One exception: where the file cannot say whether names are to be stored, they are not.
    """
    config = Config()
    try:
        raw = read_raw_config()
    except ConfigError:
        config.collect_names = False
        return config
    if not isinstance(raw.get("collect_names", True), bool):
        config.collect_names = False
    for spec in fields(Config):
        if spec.name in raw:
            value = valid_value(spec.name, raw[spec.name])
            if value is not None:
                setattr(config, spec.name, value)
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
