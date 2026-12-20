"""Evaluation of the guard log: how often the budget guard did nothing, hinted or asked at a subagent start.

Own module, not part of ``guard``: the hook loads ``guard`` on every Agent start and must stay small and fast,
the evaluation is only needed by the command, the MCP tool, ``tokentempo json``. Reads only
the fields ``ts``, ``decision``, ``family`` and ``level`` of each line, never the task text or the session.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from . import costs, guard, paths
from .i18n import Translator
from .jsonio import nonempty_str, read_jsonl, safe_text

DEFAULT_DAYS = 7
MAX_DAYS = guard.LOG_KEEP_DAYS  # the log keeps no more
MISSING = "missing"             # lines from before the decision was logged, or fields that are missing
# A real "unknown" (family not determinable, budget status) is a different value and stays apart.
DECISIONS = ("none", "hint", "ask", "ask_unattended", MISSING)
SCHEMA_VERSION = 2


def _label(value: object) -> str:
    return nonempty_str(value) or MISSING


def report(now: Optional[float] = None, days: object = DEFAULT_DAYS,
           period: Optional["tuple[float, float]"] = None) -> Dict[str, Any]:
    """Starts of the last ``days`` days per decision, requested family and level, and decision by family.

    ``period`` (start and end in Unix seconds) replaces ``days`` and counts ``start <= ts < end``.
    Raises ValueError for an invalid window (checked here for every caller).
    """
    current = now if now is not None else time.time()
    if period is not None:
        begin, end = costs.check_period(*period)
        days = costs.period_days(begin, end)
    else:
        days = costs.check_days(days, MAX_DAYS)
    decisions = {name: 0 for name in DECISIONS}
    families: Dict[str, int] = {}
    levels: Dict[str, int] = {}
    crossing: Dict[str, Dict[str, int]] = {}
    starts = 0
    oldest: Optional[float] = None
    for line in read_jsonl(paths.guard_log_file()):
        ts = line.get("ts")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)):
            continue
        if period is not None:
            if not begin <= ts < end:
                continue
        elif not 0 <= current - ts <= days * 86400:
            continue
        decision = line.get("decision")
        decision = decision if decision in DECISIONS else MISSING
        family, level = _label(line.get("family")), _label(line.get("level"))
        starts += 1
        oldest = ts if oldest is None else min(oldest, ts)
        decisions[decision] += 1
        families[family] = families.get(family, 0) + 1
        levels[level] = levels.get(level, 0) + 1
        row = crossing.setdefault(decision, {})
        row[family] = row.get(family, 0) + 1
    return {"version": SCHEMA_VERSION, "window_days": costs.whole_days(days), "max_days": MAX_DAYS,
            "oldest_ts": oldest, "starts": starts,
            "decisions": decisions, "families": dict(sorted(families.items())), "levels": dict(sorted(levels.items())),
            "decision_by_family": {d: dict(sorted(crossing[d].items())) for d in DECISIONS if d in crossing}}


def decision_label(t: Translator, decision: str) -> str:
    return t(f"gs.d.{decision}")


def guard_period(t: Translator, data: Dict[str, Any]) -> str:
    """The window as words; singular only for exactly one day (0.5 stays plural)."""
    if data["window_days"] == 1:
        return t("gs.period.one")
    return t("gs.period", days=t.number(data["window_days"], 4, trim=True))


def guard_title(t: Translator, data: Dict[str, Any]) -> str:
    """Header line with the start count; singular for exactly one start and for a one-day window."""
    key = "gs.title.one" if data["starts"] == 1 else "gs.title"
    return t(key, starts=t.integer(data["starts"]), period=guard_period(t, data))


def format_table(data: Dict[str, Any], t: Translator) -> str:
    """Plain text of ``report``: decisions, family and level lines, then the crossing decision by family."""
    lines = [guard_title(t, data)]
    if not data["starts"]:
        return "\n".join(lines + [t("gs.empty", period=guard_period(t, data))])
    lines.append("")
    rows = [[decision_label(t, d), t.integer(n)] for d, n in data["decisions"].items() if n]
    lines += costs.table_lines([t("gs.decision"), t("gs.starts")], rows, t)
    for key, counts in (("gs.by_family", data["families"]), ("gs.by_level", data["levels"])):
        lines.append(t(key, items=", ".join(f"{safe_text(k)} {t.integer(v)}" for k, v in counts.items())))
    families = list(data["families"])
    lines += ["", t("gs.crossing")]
    rows = [[decision_label(t, d)] + [t.integer(by_family.get(f, 0)) for f in families]
            for d, by_family in data["decision_by_family"].items()]
    lines += costs.table_lines([t("gs.decision")] + families, rows, t)
    return "\n".join(lines)
