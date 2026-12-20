"""Token costs from the Claude Code session logs: baseline of model family shares and the report per
feature (branch) and per agent role.

Uses the same reader as the session scan (``sessionlogs.unique_usage``): weighted tokens
with cache reads at 0.1, plus raw sums per token kind. The role of a subagent comes from its
``meta.json`` (``agentType``, ``toolUseId``) and the budget guard log (type, requested family,
``level``, ``factor``). Message contents and task texts are never read.
"""

from __future__ import annotations

import os
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import paths, sessionlogs
from .i18n import Translator
from .jsonio import nonempty_str, safe_text, read_json, read_jsonl

BASELINE_DAYS = 14
REPORT_DAYS = 14
MAX_DAYS = 3650  # longest window any command or tool accepts
# List length of the compact output (`limit`; 0 = all). 10 features and roles keep the MCP answer well below
# the size Claude Code refuses to attach.
DEFAULT_LIMIT = 10
MAX_LIMIT = 100000
# Branches that carry no feature work; their costs go to one line.
NO_FEATURE_BRANCHES = ("main", "master", "HEAD")
UNKNOWN_ROLE = "unknown"
FAMILIES = ("opus", "sonnet", "haiku", "fable")
# Fewer measured features are no basis for estimating the share of another one.
MIN_FEATURES = 5


def model_family(model: Optional[str]) -> str:
    """Map a full model id (claude-opus-5-5) to its family by substring."""
    if not model:
        return "unknown"
    lowered = model.lower()
    for family in FAMILIES:
        if family in lowered:
            return family
    return "other"


def check_days(days: object, maximum: float = MAX_DAYS) -> float:
    """The one place that validates a window length in days (0 < days <= maximum); raises ValueError."""
    if isinstance(days, bool) or not isinstance(days, (int, float)) or not 0 < days <= maximum:
        raise ValueError(f"invalid number of days: {days!r} (more than 0, at most {whole_days(maximum)})")
    return days


def check_period(since: object, until: object) -> "tuple[float, float]":
    """The one place that validates a period given by start and end (Unix seconds, ``since < until``); raises ValueError."""
    for value in (since, until):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) == float("inf"):
            raise ValueError(f"invalid period: {since!r} to {until!r} (start and end must be numbers)")
    if not since < until:  # type: ignore[operator]
        raise ValueError(f"invalid period: {since!r} to {until!r} (the start must be before the end)")
    return since, until  # type: ignore[return-value]


def period_days(since: float, until: float) -> float:
    """Length of a period in days, to 3 places."""
    return whole_days(round((until - since) / 86400, 3))


def whole_days(days: float) -> float:
    """A whole number of days as int (7, not 7.0), a fraction as it is."""
    return int(days) if float(days).is_integer() else days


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
    raw = _zero_raw()
    log_files = list(sessionlogs.iter_log_files(roots if roots is not None else sessionlogs.log_roots(), since))
    for entry in sessionlogs.unique_usage(log_files, since, current):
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
        "files": len(log_files),
        "total_weighted": round(total, 1),
        "roles": roles,
        "raw": raw,
    }


ROLES = ("main", "subagent")


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def valid_baseline(saved: object) -> bool:
    """Whether a loaded ``baseline.json`` has the fields the comparison reads (shares are numbers)."""
    if not isinstance(saved, dict) or not _number(saved.get("since")) or not _number(saved.get("generated_at")):
        return False
    try:
        check_days(saved.get("window_days"))
    except ValueError:
        return False
    roles = saved.get("roles")
    if not isinstance(roles, dict):
        return False
    for name in ROLES:
        role = roles.get(name)
        if not isinstance(role, dict) or not _number(role.get("share")) or not isinstance(role.get("families"), dict):
            return False
        if not all(isinstance(f, dict) and _number(f.get("share")) for f in role["families"].values()):
            return False
    return True


def _pair(before: float, now: float) -> Dict[str, float]:
    return {"before": before, "now": now, "diff_pp": round((now - before) * 100, 2)}


def _window(data: Dict[str, Any]) -> Dict[str, Any]:
    return {key: data[key] for key in ("generated_at", "since", "window_days")}


def compare_baseline(saved: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    """Shares before (``saved``) and now (``current``, both as from ``baseline``) per role and family.

    A family on one side only counts as 0 on the other; the difference is in percentage points.
    """
    roles: Dict[str, Any] = {}
    for name in ROLES:
        before, now = saved["roles"][name], current["roles"][name]
        families = {family: _pair(before["families"].get(family, {}).get("share", 0.0),
                                  now["families"].get(family, {}).get("share", 0.0))
                    for family in sorted(set(before["families"]) | set(now["families"]))}
        roles[name] = {**_pair(before["share"], now["share"]), "families": families}
    return {"status": "ok", "baseline": _window(saved), "current": _window(current), "roles": roles}


def format_compare(data: Dict[str, Any], t: Translator) -> str:
    """Plain text table of ``compare_baseline``: share before, now and difference in points."""
    def day(epoch: float) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(epoch))

    def window(key: str) -> str:
        w = data[key]
        return t("costs.cmp_window", since=day(w["since"]), days=t.number(w["window_days"], 4, trim=True))

    def diff(value: float) -> str:
        value = round(value, 1) + 0.0  # a tiny negative difference shows as 0,0, not -0,0
        return ("+" if value > 0 else "") + t.number(value, 1)

    lines = [t("costs.cmp_title"), t("costs.cmp_baseline", window=window("baseline")),
             t("costs.cmp_current", window=window("current")), ""]
    rows = []
    for name, label in (("main", "costs.main"), ("subagent", "costs.subagents")):
        role = data["roles"][name]
        entries = [(t("costs.total"), role)] + list(role["families"].items())
        rows += [[t(label), family, t.pct(v["before"] * 100, 1), t.pct(v["now"] * 100, 1), diff(v["diff_pp"])]
                 for family, v in entries]
    header = [t("costs.role"), t("costs.model"), t("costs.cmp_before"), t("costs.cmp_now"), t("costs.cmp_diff")]
    return "\n".join(lines + table_lines(header, rows, t))


# ---------------------------------------------------------------- costs per feature and role

def _zero_raw() -> Dict[str, int]:
    return {key: 0 for key in sessionlogs.TOKEN_FIELDS}


def _add(target: Dict[str, Any], entry: sessionlogs.UsageEntry) -> None:
    target["weighted"] += entry.weight
    for key, value in entry.tokens.items():
        target["raw"][key] += value


def _bucket() -> Dict[str, Any]:
    return {"weighted": 0.0, "raw": _zero_raw()}


def _feature_label(branch: Optional[str]) -> Tuple[str, Optional[str]]:
    """(kind, branch): the branch of a feature item; shared branches and no branch carry none, only their kind."""
    if not branch:
        return "no_branch", None
    if branch in NO_FEATURE_BRANCHES:
        return "no_feature", None
    return "feature", branch


def _families(buckets: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {fam: _totals(b) for fam, b in sorted(buckets.items())}


def _totals(bucket: Dict[str, Any]) -> Dict[str, Any]:
    return {"weighted": bucket["weighted"], "raw": bucket["raw"]}


def _whole(value: Any) -> Any:
    """``value`` with every ``weighted`` and ``total_weighted`` rounded to a whole number."""
    if isinstance(value, dict):
        return {key: round(item) if key in ("weighted", "total_weighted") else _whole(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_whole(item) for item in value]
    return value


def _guard_log() -> Dict[str, Dict[str, Any]]:
    """guard-log lines by toolUseId; only ids and start fields are used."""
    return {e["toolUseId"]: e for e in read_jsonl(paths.guard_log_file()) if isinstance(e.get("toolUseId"), str)}


def _agent_role(path: Optional[Path], log: Dict[str, Dict[str, Any]],
                cache: Dict[Path, Tuple[str, Dict[str, Any]]]) -> Tuple[str, Dict[str, Any]]:
    """(role, start) of a subagent transcript from its meta.json (agentType, toolUseId) and the guard-log.

    ``start`` holds ``level``, requested ``family`` and ``factor`` of the logged start (empty without one).
    The description in meta.json is the task text and is never read.
    """
    if path is None or "subagents" not in path.parts:
        return UNKNOWN_ROLE, {}
    if path in cache:
        return cache[path]
    meta = read_json(path.with_name(path.stem + ".meta.json"))
    meta = meta if isinstance(meta, dict) else {}
    started = log.get(meta["toolUseId"]) if isinstance(meta.get("toolUseId"), str) else None
    role = nonempty_str(meta.get("agentType")) or (nonempty_str(started.get("subagent_type")) if started else None)
    start: Dict[str, Any] = {}
    if started:
        factor = started.get("factor")
        start = {"level": nonempty_str(started.get("level")), "family": nonempty_str(started.get("family")),
                 "factor": factor if isinstance(factor, (int, float)) and not isinstance(factor, bool) else None}
    cache[path] = (role or UNKNOWN_ROLE, start)
    return cache[path]


def check_options(limit: object = DEFAULT_LIMIT, project: object = None, branch: object = None) -> int:
    """The one place that validates ``limit``, ``project`` and ``branch``; raises ValueError.

    Returns the limit as ``int`` (JSON clients may send a whole number as ``5.0``).
    """
    if isinstance(limit, float) and limit.is_integer():
        limit = int(limit)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 0 <= limit <= MAX_LIMIT:
        raise ValueError(f"invalid limit: {limit!r} (whole number from 0 to {MAX_LIMIT}, 0 = all)")
    for name, value in (("project", project), ("branch", branch)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{name} must be a non-empty string")
    return limit


def resolve_project(project: str) -> str:
    """A project filter as an absolute path: ``~`` expanded, relative paths taken from the working directory."""
    return os.path.abspath(os.path.expanduser(project))


class _Tally:
    """The sums of one report: per project and branch, per role, per model family."""

    def __init__(self, log: Dict[str, Dict[str, Any]], cache: Dict[Path, Tuple[str, Dict[str, Any]]]) -> None:
        self.log, self.cache = log, cache
        self.features: Dict[Tuple[Optional[str], str, Optional[str]], Dict[str, Any]] = {}
        self.roles: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.whole = _bucket()
        self.by_family: Dict[str, Dict[str, Any]] = {}
        self.by_part = {"main": _bucket(), "subagent": _bucket()}
        self.part_families: Dict[str, Dict[str, Dict[str, Any]]] = {"main": {}, "subagent": {}}

    def add(self, entry: sessionlogs.UsageEntry) -> None:
        family = model_family(entry.model)
        kind, label = _feature_label(entry.branch)
        # Keyed by kind as well: with no branch name, no_feature and no_branch would fall together.
        feature = self.features.setdefault((entry.project, kind, label), {
            "project": entry.project, "feature": label, "kind": kind, "total": _bucket(),
            "main": {"total": _bucket(), "families": {}}, "subagent": {"total": _bucket(), "families": {}}})
        part = feature["subagent" if entry.sidechain else "main"]
        _add(feature["total"], entry)
        _add(part["total"], entry)
        _add(part["families"].setdefault(family, _bucket()), entry)
        if entry.sidechain:
            role, start = _agent_role(entry.path, self.log, self.cache)
            slot = self.roles.setdefault((role, family), {"role": role, "family": family, **_bucket(), "agents": set(),
                                                            "levels": {}, "requested": {}, "factors": []})
            _add(slot, entry)
            first_line = entry.path is not None and entry.path not in slot["agents"]
            slot["agents"].add(entry.path)
            if first_line:  # the start is counted once per transcript, not per response
                for field, counts in (("level", slot["levels"]), ("family", slot["requested"])):
                    if start.get(field):
                        counts[start[field]] = counts.get(start[field], 0) + 1
                if start.get("factor") is not None:
                    slot["factors"].append(start["factor"])
        _add(self.whole, entry)
        _add(self.by_family.setdefault(family, _bucket()), entry)
        name = "subagent" if entry.sidechain else "main"
        _add(self.by_part[name], entry)
        _add(self.part_families[name].setdefault(family, _bucket()), entry)

    def result(self, current: float, since: float, window_days: float, files: int, rounded: bool) -> Dict[str, Any]:
        feature_list = []
        for feature in sorted(self.features.values(), key=lambda f: -f["total"]["weighted"]):
            item = {"project": feature["project"], "feature": feature["feature"], "kind": feature["kind"],
                    **_totals(feature["total"])}
            for name in ("main", "subagent"):
                part = feature[name]
                item[name] = {**_totals(part["total"]),
                              "families": {fam: _totals(b) for fam, b in sorted(part["families"].items())}}
            feature_list.append(item)
        role_list = []
        for slot in sorted(self.roles.values(), key=lambda slot: -slot["weighted"]):
            role_list.append({"role": slot["role"], "family": slot["family"], "agents": len(slot["agents"]),
                              **_totals(slot), "levels": dict(sorted(slot["levels"].items())),
                              "requested": dict(sorted(slot["requested"].items())),
                              "factor_median": round(statistics.median(slot["factors"]), 4) if slot["factors"] else None})
        result = {"generated_at": int(current), "since": int(since), "window_days": window_days,
                  "files": files, "total_weighted": self.whole["weighted"], "raw": self.whole["raw"],
                  "families": _families(self.by_family),
                  "main": {**_totals(self.by_part["main"]), "families": _families(self.part_families["main"])},
                  "subagent": {**_totals(self.by_part["subagent"]),
                               "families": _families(self.part_families["subagent"])},
                  "features": feature_list, "roles": role_list}
        return _whole(result) if rounded else result


def report(now: Optional[float] = None, roots: Optional[List[Path]] = None,
           days: float = REPORT_DAYS, project: Optional[str] = None,
           branch: Optional[str] = None, rounded: bool = True,
           period: Optional["tuple[float, float]"] = None) -> Dict[str, Any]:
    """Weighted and raw tokens per project and branch (split by main/subagent and model family) and per role.

    Weighted tokens come out as whole numbers; with ``rounded=False`` they stay exact, for callers that sum
    them and round once.

    ``project`` (the directory or anything inside or around it, as for the estimate) and ``branch`` keep only
    the matching entries; every sum, including the totals, is over those.

    ``period`` (start and end in Unix seconds) replaces ``days``: it counts ``start <= ts < end``, half open, so
    that two periods side by side count every entry once. ``days`` counts up to and including ``now``.
    """
    current = now if now is not None else time.time()
    if period is not None:
        return _reports([check_period(*period)], current, roots, project, branch, rounded)[0]
    return _reports([(current - days * 86400, current)], current, roots, project, branch, rounded,
                    window_days=whole_days(days), half_open=False)[0]


def report_periods(periods: List["tuple[float, float]"], now: Optional[float] = None,
                   roots: Optional[List[Path]] = None, rounded: bool = True) -> List[Dict[str, Any]]:
    """One report per half open period (as ``report(period=...)``), from a single pass over the logs.

    The log files are read once for all periods, not once per period; ``files`` and ``generated_at`` are the
    same in every report. Raises ValueError if a period is invalid.
    """
    current = now if now is not None else time.time()
    return _reports([check_period(*period) for period in periods], current, roots, None, None, rounded)


def _reports(spans: List["tuple[float, float]"], current: float, roots: Optional[List[Path]],
             project: Optional[str], branch: Optional[str], rounded: bool,
             window_days: Optional[float] = None, half_open: bool = True) -> List[Dict[str, Any]]:
    log = _guard_log()
    cache: Dict[Path, Tuple[str, Dict[str, Any]]] = {}
    tallies = [_Tally(log, cache) for _ in spans]
    base = resolve_project(project) if project else None
    first, last = min(s[0] for s in spans), max(s[1] for s in spans)
    log_files = list(sessionlogs.iter_log_files(roots if roots is not None else sessionlogs.log_roots(), first))
    for entry in sessionlogs.unique_usage(log_files, first, last):
        if base is not None and not _related(entry.project, base):
            continue
        if branch is not None and entry.branch != branch:
            continue
        for (since, until), tally in zip(spans, tallies):
            if entry.ts >= since and (entry.ts < until if half_open else entry.ts <= until):
                tally.add(entry)
    return [tally.result(current, since, window_days if window_days is not None else period_days(since, until),
                         len(log_files), rounded)
            for (since, until), tally in zip(spans, tallies)]


def limited(data: Dict[str, Any], limit: int = DEFAULT_LIMIT, project: Optional[str] = None,
            branch: Optional[str] = None) -> Dict[str, Any]:
    """The compact form of a ``report``: the biggest ``limit`` features and roles (0 = all), with the counts.

    Both lists are already sorted by weighted tokens. The sums stay those of all items;
    ``*_total`` and ``*_omitted`` say how many items exist and how many were left out.
    """
    cut = limit or None
    result = dict(data)
    for name in ("features", "roles"):
        result[name] = data[name][:cut]
        result[f"{name}_total"] = len(data[name])
        result[f"{name}_omitted"] = len(data[name]) - len(result[name])
    result["limit"] = limit
    result["filter"] = {"project": project, "branch": branch}
    return result


def _related(project: Optional[str], base: str) -> bool:
    """Same directory, or one inside the other (worktrees and subdirectories of a repository)."""
    if not project:
        return False
    a, b = os.path.normpath(project), os.path.normpath(base)
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def feature_basis(data: Dict[str, Any], branch: str, project: Optional[str] = None,
                  cwd: Optional[str] = None) -> Dict[str, Any]:
    """Weighted tokens of one feature branch from a ``report``, and how many features were measured.

    A feature counts as measured if it is a branch item (kind ``feature``, not ``no_feature``/``no_branch``)
    with tokens in the window, in any project. ``status``: ``no_basis`` below ``MIN_FEATURES``,
    ``branch_not_found`` (also: not in the given project), ``ambiguous`` (branch in several projects, none given
    and none contains the working directory), else ``ok`` with the sum over the matching projects.
    """
    items = [f for f in data["features"] if f["kind"] == "feature" and f["weighted"] > 0]
    result: Dict[str, Any] = {"status": "ok", "features_measured": len(items), "weighted": None, "projects": []}
    if len(items) < MIN_FEATURES:
        result["status"] = "no_basis"
        return result
    found = [f for f in items if f["feature"] == branch]
    if project:
        found = [f for f in found if _related(f["project"], resolve_project(project))]
    elif len({f["project"] for f in found}) > 1:
        here = [f for f in found if _related(f["project"], cwd if cwd is not None else os.getcwd())]
        if not here:
            result["status"] = "ambiguous"
            result["projects"] = sorted({f["project"] for f in found if f["project"]})
            return result
        found = here
    if not found:
        result["status"] = "branch_not_found"
        return result
    result["weighted"] = round(sum(f["weighted"] for f in found))
    result["projects"] = sorted({f["project"] for f in found if f["project"]})
    return result


def format_table(data: Dict[str, Any], t: Translator) -> str:
    """Plain text tables of ``report``: per project and feature, then per role and model family."""
    lines = [t("costs.title", days=t.number(data["window_days"], 4, trim=True),
               cache=t.number(sessionlogs.CACHE_READ_WEIGHT, 1), total=t.integer(data["total_weighted"]))]
    if "families" in data:
        lines.append(t("costs.summary", families=", ".join(f"{fam} {t.integer(v['weighted'])}"
                                                           for fam, v in data["families"].items()) or "-",
                       main=t.integer(data["main"]["weighted"]), subagents=t.integer(data["subagent"]["weighted"])))
    active = [t(key, value=safe_text(value)) for key, value in
              (("costs.filter_project", (data.get("filter") or {}).get("project")),
               ("costs.filter_branch", (data.get("filter") or {}).get("branch"))) if value]
    if active:
        lines.append(t("costs.filter", filters=", ".join(active)))
    lines.append("")
    header = [t(key) for key in ("costs.project", "costs.feature", "costs.total", "costs.main", "costs.subagents")]
    home = str(Path.home())
    rows = [[_short(f["project"], home), feature_name(f, t), t.integer(f["weighted"]),
             _split(f["main"], t), _split(f["subagent"], t)] for f in data["features"]]
    lines += table_lines(header, rows, t)
    lines += _more(data.get("features_omitted", 0), t)
    lines += ["", t("costs.roles_title")]
    rows = [[t("costs.unknown_role") if r["role"] == UNKNOWN_ROLE else r["role"], r["family"], str(r["agents"]),
             t.integer(r["weighted"]),
             ", ".join(f"{k} {v}" for k, v in r["levels"].items()) or "-",
             ", ".join(f"{k} {v}" for k, v in r["requested"].items()) or "-",
             t.number(r["factor_median"], 4, trim=True)]
            for r in data["roles"]]
    header = [t(key) for key in ("costs.role", "costs.model", "costs.runs", "costs.weighted", "costs.level",
                                 "costs.requested", "costs.factor")]
    lines += table_lines(header, rows, t)
    lines += _more(data.get("roles_omitted", 0), t)
    return "\n".join(lines)


def _more(omitted: int, t: Translator) -> List[str]:
    return [t("costs.more", n=t.integer(omitted))] if omitted else []


def feature_name(feature: Dict[str, Any], t: Translator) -> str:
    """The branch, or a translated name for the lines that carry no feature (JSON carries only the kind)."""
    return {"no_feature": t("costs.no_feature"), "no_branch": t("costs.no_branch")}.get(feature["kind"],
                                                                                         feature["feature"])


def _short(project: Optional[str], home: str) -> str:
    if not project:
        return "-"
    return "~" + project[len(home):] if project == home or project.startswith(home + "/") else project


def _split(part: Dict[str, Any], t: Translator) -> str:
    if not part["weighted"]:
        return "-"
    families = ", ".join(f"{fam} {t.integer(v['weighted'])}" for fam, v in part["families"].items())
    return f"{t.integer(part['weighted'])} ({families})"


def table_lines(header: List[str], rows: List[List[str]], t: Translator) -> List[str]:
    if not rows:
        return [t("costs.no_data")]
    header = [safe_text(cell) for cell in header]  # cells carry foreign values (cwd, branch, agentType)
    rows = [[safe_text(cell) for cell in row] for row in rows]
    widths = [max(len(str(row[i])) for row in [header] + rows) for i in range(len(header))]
    def fmt(row: List[str]) -> str:
        return "  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)).rstrip()
    return [fmt(header), fmt(["-" * w for w in widths])] + [fmt(row) for row in rows]
