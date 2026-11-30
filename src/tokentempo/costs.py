"""Token costs from the Claude Code session logs (baseline of model family shares).

Uses the same reader as the session scan (``sessionlogs.iter_usage``): weighted tokens
with cache reads at 0.1, plus raw sums per token kind. Message contents are never read.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List, Optional

from . import sessionlogs

BASELINE_DAYS = 14
FAMILIES = ("opus", "sonnet", "haiku")


def model_family(model: Optional[str]) -> str:
    """Map a full model id (claude-opus-5-5) to its family by substring."""
    if not model:
        return "unknown"
    lowered = model.lower()
    for family in FAMILIES:
        if family in lowered:
            return family
    return "other"


def _share(part: float, total: float) -> float:
    return round(part / total, 4) if total > 0 else 0.0


def baseline(now: Optional[float] = None, roots: Optional[List[Path]] = None,
             days: int = BASELINE_DAYS) -> Dict[str, object]:
    """Share of weighted tokens per model family, split into main session and subagents.

    Shares are fractions of all weighted tokens in the window, so main and subagent
    together sum to 1.
    """
    current = now if now is not None else time.time()
    since = current - days * 86400
    weights: Dict[str, Dict[str, float]] = {"main": {}, "subagent": {}}
    raw = {key: 0 for key in sessionlogs.TOKEN_FIELDS}
    paths = list(sessionlogs.iter_log_files(roots if roots is not None else sessionlogs.log_roots(), since))
    for entry in sessionlogs.unique_usage(paths, since, current):
        role = weights["subagent" if entry.sidechain else "main"]
        family = model_family(entry.model)
        role[family] = role.get(family, 0.0) + entry.weight
        for key, value in entry.tokens.items():
            raw[key] += value
    total = sum(sum(role.values()) for role in weights.values())
    roles = {}
    for name, families in weights.items():
        role_total = sum(families.values())
        roles[name] = {
            "weighted": round(role_total, 1),
            "share": _share(role_total, total),
            "families": {family: {"weighted": round(value, 1), "share": _share(value, total)}
                         for family, value in sorted(families.items())},
        }
    return {
        "generated_at": int(current),
        "since": int(since),
        "window_days": days,
        "files": len(paths),
        "total_weighted": round(total, 1),
        "roles": roles,
        "raw": raw,
    }
