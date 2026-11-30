"""Token costs from the Claude Code session logs: baseline of model family shares and the report per
feature (branch) and per agent role.

Uses the same reader as the session scan (``sessionlogs.unique_usage``): weighted tokens
with cache reads at 0.1, plus raw sums per token kind. The role of a subagent comes from its
``meta.json`` (``agentType``, ``toolUseId``) and the budget guard log (type, requested family,
``lage``, ``factor``). Message contents and task texts are never read.
"""

from __future__ import annotations

import os
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import paths, sessionlogs
from .jsonio import read_json

BASELINE_DAYS = 14
REPORT_DAYS = 14
# Branches that carry no feature work; their costs go to one line.
NO_FEATURE_BRANCHES = ("main", "master", "HEAD")
NO_FEATURE = "ohne Feature"
NO_BRANCH = "ohne Branch"
UNKNOWN_ROLE = "unbekannt"
FAMILIES = ("opus", "sonnet", "haiku")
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


# ---------------------------------------------------------------- costs per feature and role

def _zero_raw() -> Dict[str, int]:
    return {key: 0 for key in sessionlogs.TOKEN_FIELDS}


def _add(target: Dict[str, Any], entry: sessionlogs.UsageEntry) -> None:
    target["weighted"] += entry.weight
    for key, value in entry.tokens.items():
        target["raw"][key] += value


def _bucket() -> Dict[str, Any]:
    return {"weighted": 0.0, "raw": _zero_raw()}


def _feature_label(branch: Optional[str]) -> Tuple[str, str]:
    """(kind, label): a feature branch, shared branches as 'ohne Feature', no branch as 'ohne Branch'."""
    if not branch:
        return "no_branch", NO_BRANCH
    if branch in NO_FEATURE_BRANCHES:
        return "no_feature", NO_FEATURE
    return "feature", branch


def _rounded(bucket: Dict[str, Any]) -> Dict[str, Any]:
    return {"weighted": round(bucket["weighted"], 1), "raw": bucket["raw"]}


def _guard_log() -> Dict[str, Dict[str, Any]]:
    """guard-log lines by toolUseId (shared reader of the guard); only ids and start fields are used."""
    from .guard import read_log  # lazy: guard imports model_family from here
    return {e["toolUseId"]: e for e in read_log(paths.guard_log_file()) if isinstance(e.get("toolUseId"), str)}


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value else None


def _agent_role(path: Optional[Path], log: Dict[str, Dict[str, Any]],
                cache: Dict[Path, Tuple[str, Dict[str, Any]]]) -> Tuple[str, Dict[str, Any]]:
    """(role, start) of a subagent transcript from its meta.json (agentType, toolUseId) and the guard-log.

    ``start`` holds ``lage``, requested ``family`` and ``factor`` of the logged start (empty without one).
    The description in meta.json is the task text and is never read.
    """
    if path is None or "subagents" not in path.parts:
        return UNKNOWN_ROLE, {}
    if path in cache:
        return cache[path]
    meta = read_json(path.with_name(path.stem + ".meta.json"))
    meta = meta if isinstance(meta, dict) else {}
    started = log.get(meta["toolUseId"]) if isinstance(meta.get("toolUseId"), str) else None
    role = _text(meta.get("agentType")) or (_text(started.get("subagent_type")) if started else None)
    start: Dict[str, Any] = {}
    if started:
        factor = started.get("factor")
        start = {"lage": _text(started.get("lage")), "family": _text(started.get("family")),
                 "factor": factor if isinstance(factor, (int, float)) and not isinstance(factor, bool) else None}
    cache[path] = (role or UNKNOWN_ROLE, start)
    return cache[path]


def report(now: Optional[float] = None, roots: Optional[List[Path]] = None,
           days: float = REPORT_DAYS) -> Dict[str, Any]:
    """Weighted and raw tokens per project and branch (split by main/subagent and model family) and per role."""
    current = now if now is not None else time.time()
    since = current - days * 86400
    log = _guard_log()
    cache: Dict[Path, Tuple[str, Dict[str, Any]]] = {}
    features: Dict[Tuple[Optional[str], str], Dict[str, Any]] = {}
    roles: Dict[Tuple[str, str], Dict[str, Any]] = {}
    agents: Dict[Tuple[str, str], set] = {}
    total, raw = 0.0, _zero_raw()
    log_files = list(sessionlogs.iter_log_files(roots if roots is not None else sessionlogs.log_roots(), since))
    for entry in sessionlogs.unique_usage(log_files, since, current):
        family = model_family(entry.model)
        kind, label = _feature_label(entry.branch)
        feature = features.setdefault((entry.project, label), {
            "project": entry.project, "feature": label, "kind": kind, "total": _bucket(),
            "main": {"total": _bucket(), "families": {}}, "subagent": {"total": _bucket(), "families": {}}})
        part = feature["subagent" if entry.sidechain else "main"]
        _add(feature["total"], entry)
        _add(part["total"], entry)
        _add(part["families"].setdefault(family, _bucket()), entry)
        if entry.sidechain:
            role, start = _agent_role(entry.path, log, cache)
            slot = roles.setdefault((role, family), {"role": role, "family": family, **_bucket(), "lagen": {},
                                                       "requested": {}, "factors": []})
            _add(slot, entry)
            agents.setdefault((role, family), set()).add(entry.path)
            if entry.path is not None and (entry.path, family) not in slot.setdefault("_counted", set()):
                slot["_counted"].add((entry.path, family))
                if start.get("lage"):
                    slot["lagen"][start["lage"]] = slot["lagen"].get(start["lage"], 0) + 1
                if start.get("family"):
                    slot["requested"][start["family"]] = slot["requested"].get(start["family"], 0) + 1
                if start.get("factor") is not None:
                    slot["factors"].append(start["factor"])
        total += entry.weight
        for key, value in entry.tokens.items():
            raw[key] += value
    feature_list = []
    for feature in sorted(features.values(), key=lambda f: -f["total"]["weighted"]):
        item = {"project": feature["project"], "feature": feature["feature"], "kind": feature["kind"],
                **_rounded(feature["total"])}
        for name in ("main", "subagent"):
            part = feature[name]
            item[name] = {**_rounded(part["total"]),
                          "families": {fam: _rounded(b) for fam, b in sorted(part["families"].items())}}
        feature_list.append(item)
    role_list = []
    for key, slot in sorted(roles.items(), key=lambda kv: -kv[1]["weighted"]):
        role_list.append({"role": slot["role"], "family": slot["family"], "agents": len(agents[key]),
                          **_rounded(slot), "lagen": dict(sorted(slot["lagen"].items())),
                          "requested": dict(sorted(slot["requested"].items())),
                          "factor_median": round(statistics.median(slot["factors"]), 4) if slot["factors"] else None})
    return {"generated_at": int(current), "since": int(since), "window_days": days, "files": len(log_files),
            "total_weighted": round(total, 1), "raw": raw, "features": feature_list, "roles": role_list}


def _related(project: Optional[str], base: str) -> bool:
    """Same directory, or one inside the other (worktrees and subdirectories of a repository)."""
    if not project:
        return False
    a, b = os.path.normpath(project), os.path.normpath(base)
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def feature_basis(data: Dict[str, Any], branch: str, project: Optional[str] = None,
                  cwd: Optional[str] = None) -> Dict[str, Any]:
    """Weighted tokens of one feature branch from a ``report``, and how many features were measured.

    A feature counts as measured if it is a branch item (kind ``feature``, not "ohne Feature"/"ohne Branch")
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
        found = [f for f in found if _related(f["project"], os.path.expanduser(project))]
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
    result["weighted"] = round(sum(f["weighted"] for f in found), 1)
    result["projects"] = sorted({f["project"] for f in found if f["project"]})
    return result


def _tokens(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


def format_table(data: Dict[str, Any]) -> str:
    """Plain text tables of ``report``: per project and feature, then per role and model family."""
    lines = [f"Kosten der letzten {data['window_days']:g} Tage (gewichtete Tokens, Cache-Lesen mit 0,1), "
             f"gesamt {_tokens(data['total_weighted'])}", ""]
    header = ["Projekt", "Feature", "gesamt", "Hauptsitzung", "Subagenten"]
    home = str(Path.home())
    rows = [[_short(f["project"], home),  f["feature"], _tokens(f["weighted"]),
             _split(f["main"]), _split(f["subagent"])] for f in data["features"]]
    lines += _table(header, rows)
    lines += ["", "Je Rolle und Modellfamilie (Subagenten)"]
    rows = [[r["role"], r["family"], str(r["agents"]), _tokens(r["weighted"]),
             ", ".join(f"{k} {v}" for k, v in r["lagen"].items()) or "-",
             ", ".join(f"{k} {v}" for k, v in r["requested"].items()) or "-",
             f"{r['factor_median']:g}".replace(".", ",") if r["factor_median"] is not None else "-"]
            for r in data["roles"]]
    lines += _table(["Rolle", "Modell", "Läufe", "gewichtet", "Lage beim Start", "angefordert", "Faktor"], rows)
    return "\n".join(lines)


def _short(project: Optional[str], home: str) -> str:
    if not project:
        return "-"
    return "~" + project[len(home):] if project == home or project.startswith(home + "/") else project


def _split(part: Dict[str, Any]) -> str:
    if not part["weighted"]:
        return "-"
    families = ", ".join(f"{fam} {_tokens(v['weighted'])}" for fam, v in part["families"].items())
    return f"{_tokens(part['weighted'])} ({families})"


def _table(header: List[str], rows: List[List[str]]) -> List[str]:
    if not rows:
        return ["(keine Daten)"]
    widths = [max(len(str(row[i])) for row in [header] + rows) for i in range(len(header))]
    def fmt(row: List[str]) -> str:
        return "  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)).rstrip()
    return [fmt(header), fmt(["-" * w for w in widths])] + [fmt(row) for row in rows]
