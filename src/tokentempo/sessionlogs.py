"""Cold start: rebuild an hourly activity history from Claude Code session logs.

Only timestamps and token counts are taken from the logs; message contents are
never stored or analysed. The result is a weighting of activity over time, used as
an early guess of the weekly rhythm until enough real usage weeks are recorded.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .sources import parse_timestamp

HISTORY_WEEKS = 12
# Cache reads are much cheaper than fresh input or output tokens.
CACHE_READ_WEIGHT = 0.1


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


def _usage_weight(usage: Dict[str, object]) -> float:
    def number(key: str) -> float:
        value = usage.get(key)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0

    return (number("input_tokens") + number("output_tokens") + number("cache_creation_input_tokens")
            + CACHE_READ_WEIGHT * number("cache_read_input_tokens"))


def _entries(path: Path) -> Iterable[Tuple[Optional[str], int, float]]:
    """Yield (dedupe key, epoch seconds, weight) for every assistant response with usage."""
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
            except ValueError:
                continue
            message = record.get("message") if isinstance(record, dict) else None
            usage = message.get("usage") if isinstance(message, dict) else None
            ts = parse_timestamp(record.get("timestamp"))
            if not isinstance(usage, dict) or ts is None:
                continue
            key = f"{message.get('id')}:{record.get('requestId')}" if message.get("id") else None
            yield key, ts, _usage_weight(usage)


def build_history(now: Optional[float] = None, roots: Optional[List[Path]] = None) -> Optional[Dict[str, object]]:
    """Hourly activity of the last weeks, or None if no session logs exist."""
    current = now if now is not None else time.time()
    since = current - HISTORY_WEEKS * 7 * 86400
    hours: Dict[int, float] = {}
    seen: Set[str] = set()
    files = 0
    for root in roots if roots is not None else log_roots():
        for path in root.rglob("*.jsonl"):
            try:
                if path.stat().st_mtime < since:
                    continue
            except OSError:
                continue
            files += 1
            for key, ts, weight in _entries(path):
                if ts < since or ts > current or weight <= 0:
                    continue
                if key is not None:
                    if key in seen:
                        continue
                    seen.add(key)
                hour = ts // 3600
                hours[hour] = hours.get(hour, 0.0) + weight
    if not hours:
        return None
    first, last = min(hours), int(current // 3600)
    return {
        "generated_at": int(current),
        "files": files,
        "start_hour": first,
        "values": [round(hours.get(h, 0.0), 1) for h in range(first, last + 1)],
    }
