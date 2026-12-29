"""Reader for Claude Code session logs, and the cold start built on it.

Only timestamps, token counts and metadata (the fields of ``UsageEntry``) are taken
from the logs; message contents are never stored or analysed.
The cold start rebuilds an hourly weighting of activity, used as an early guess of
the weekly rhythm until enough real usage weeks are recorded.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple, Optional, Set

from .jsonio import nonempty_str
from .sources import parse_timestamp

HISTORY_WEEKS = 12
# Placeholder responses Claude Code writes itself (errors, interruptions); never a model call.
SYNTHETIC_MODEL = "<synthetic>"
# Cache reads are much cheaper than fresh input or output tokens.
CACHE_READ_WEIGHT = 0.1
# Claude Code deletes session logs not active for `cleanupPeriodDays`; without the setting after this many days.
CLAUDE_CODE_RETENTION_DAYS = 30
# Beyond this a token count is broken input, not usage.
MAX_TOKENS = 10 ** 9


def configured_retention_days(settings: object) -> Optional[int]:
    """``cleanupPeriodDays`` of Claude Code's settings, None where Claude Code uses its default."""
    days = settings.get("cleanupPeriodDays") if isinstance(settings, dict) else None
    # Anything but a whole number of days (text, bool, negative) is as good as no entry.
    if not isinstance(days, int) or isinstance(days, bool) or days < 0:
        return None
    return days


def log_roots() -> List[Path]:
    roots = []
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if config_dir:
        roots.append(Path(config_dir).expanduser() / "projects")
    roots += [Path.home() / ".claude" / "projects", Path.home() / ".config" / "claude" / "projects"]
    seen, result = set(), []
    for root in roots:
        if root.is_dir() and root.resolve() not in seen:
            seen.add(root.resolve())
            result.append(root)
    return result


TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


class UsageEntry(NamedTuple):
    """One assistant response with usage. Never carries message content."""

    key: Optional[str]          # message.id:requestId, for dedupe across files
    ts: int                     # epoch seconds
    weight: float               # weighted tokens (cache reads 0.1)
    model: Optional[str]        # full model id, e.g. claude-opus-5-5
    branch: Optional[str]       # gitBranch, "HEAD" when detached
    sidechain: bool             # subagent (isSidechain or file under subagents/)
    project: Optional[str]      # cwd of the session
    tokens: Dict[str, int]      # raw sums per token kind
    path: Optional[Path] = None  # the log file the entry came from (subagent role lookup)
    effort: Optional[str] = None
    speed: Optional[str] = None  # usage.speed, "fast" in fast mode
    agent: Optional[str] = None  # attributionAgent
    skill: Optional[str] = None  # attributionSkill
    mcp_server: Optional[str] = None  # attributionMcpServer
    entrypoint: Optional[str] = None
    thinking: int = 0  # thinking tokens, already part of the output tokens


def _count(value: object) -> Optional[int]:
    """A token count: 0 where the log has none, None for a number no response can have."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return 0
    return int(value) if 0 <= value <= MAX_TOKENS else None  # also refuses NaN and Infinity


def _raw_tokens(usage: Dict[str, object]) -> Optional[Dict[str, int]]:
    result = {key: _count(usage.get(key)) for key in TOKEN_FIELDS}
    return None if None in result.values() else result


def _weight(tokens: Dict[str, int]) -> float:
    return (tokens["input_tokens"] + tokens["output_tokens"] + tokens["cache_creation_input_tokens"]
            + CACHE_READ_WEIGHT * tokens["cache_read_input_tokens"])


def iter_usage(path: Path) -> Iterable[UsageEntry]:
    """Yield one entry for every assistant response with usage in a session log."""
    in_subagents = "subagents" in path.parts
    try:
        handle = path.open("r", encoding="utf-8", errors="replace")
    except OSError:
        return
    with handle:
        for line in handle:
            if '"usage"' not in line:
                continue  # cheap pre-filter, most lines carry no usage
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):  # deep nesting raises RecursionError
                continue
            message = record.get("message") if isinstance(record, dict) else None
            usage = message.get("usage") if isinstance(message, dict) else None
            if not isinstance(usage, dict):
                continue
            try:
                ts = parse_timestamp(record.get("timestamp"))
            except (OverflowError, ValueError):  # Infinity or NaN as a time
                continue
            key = f"{message.get('id')}:{record.get('requestId')}" if message.get("id") else None
            tokens = _raw_tokens(usage)
            details = usage.get("output_tokens_details")
            thinking = _count(details.get("thinking_tokens") if isinstance(details, dict) else None)
            if ts is None or tokens is None or thinking is None:
                continue
            yield UsageEntry(key, ts, _weight(tokens), nonempty_str(message.get("model")), nonempty_str(record.get("gitBranch")),
                             record.get("isSidechain") is True or in_subagents, nonempty_str(record.get("cwd")), tokens,
                             path, *(nonempty_str(value) for value in (
                                 record.get("effort"), usage.get("speed"), record.get("attributionAgent"),
                                 record.get("attributionSkill"), record.get("attributionMcpServer"),
                                 record.get("entrypoint"))), thinking)


def iter_log_files(roots: List[Path], since: float) -> Iterable[Path]:
    """Session log files (main sessions and subagents) written since ``since``."""
    for root in roots:
        for path in root.rglob("*.jsonl"):
            try:
                if path.stat().st_mtime < since:
                    continue
            except OSError:
                continue
            yield path


def unique_usage(paths: Iterable[Path], since: float, until: float) -> Iterable[UsageEntry]:
    """Entries in [since, until] with tokens, without <synthetic> responses, each response once.

    Claude Code writes one response to several lines (one per content block) with the
    same message.id:requestId; only the first counts.
    """
    seen: Set[str] = set()
    for path in paths:
        for entry in iter_usage(path):
            if entry.ts < since or entry.ts > until or entry.weight <= 0 or entry.model == SYNTHETIC_MODEL:
                continue
            if entry.key is not None:
                if entry.key in seen:
                    continue
                seen.add(entry.key)
            yield entry


def build_history(now: Optional[float] = None, roots: Optional[List[Path]] = None) -> Optional[Dict[str, object]]:
    """Hourly activity of the last weeks, or None if no session logs exist."""
    current = now if now is not None else time.time()
    since = current - HISTORY_WEEKS * 7 * 86400
    hours: Dict[int, float] = {}
    paths = list(iter_log_files(roots if roots is not None else log_roots(), since))
    for entry in unique_usage(paths, since, current):
        hour = entry.ts // 3600
        hours[hour] = hours.get(hour, 0.0) + entry.weight
    if not hours:
        return None
    first, last = min(hours), int(current // 3600)
    return {
        "generated_at": int(current),
        "files": len(paths),
        "start_hour": first,
        "values": [round(hours.get(h, 0.0), 1) for h in range(first, last + 1)],
    }
