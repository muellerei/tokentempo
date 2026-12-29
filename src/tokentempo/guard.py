"""Agent budget guard: PreToolUse hook for Agent.

Decides per subagent start: nothing, a one-line hint (additionalContext) or a question
(permissionDecision ask), from the tightest window in budget.json, the effective model
of the start and the number of subagents already running. It never sets a model and
never denies. Every error ends silently: the hook must not disturb Claude Code.
"""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import budget, locking, paths
from .config import Config, load_config
from .costs import model_family
from .forecast import STATUS_EARLY, STATUS_EASE, STATUS_LIMITED
from .i18n import Translator, detect_language
from .jsonio import read_json, read_jsonl
from .sessionlogs import SYNTHETIC_MODEL

# Built-in subagent types without a role file.
BUILTIN_MODELS = {"Explore": "haiku", "general-purpose": "inherit", "Plan": "inherit", "claude-code-guide": "inherit"}
TRANSCRIPT_TAIL_BYTES = 256 * 1024
RUNNING_TRANSCRIPT_SECONDS = 600   # a subagent log untouched for longer belongs to a crashed agent
LOGGED_START_SECONDS = 60          # a logged start without meta.json counts this long
LOG_KEEP_DAYS = 35                 # long enough for a review after four weeks
LOG_KEEP_SECONDS = LOG_KEEP_DAYS * 86400
PRUNE_INTERVAL_SECONDS = 86400

# An expensive start is any determined family but the two cheap ones (a new or foreign model is not cheap
# until listed); "unknown" (model not determinable) is decided by tightness and parallel runs alone.
EXPENSIVE_FAMILIES = ("opus", "fable", "other")
ROLE_FILE_BYTES = 8192

_WINDOW_KEYS = {"week": "guard.week", "five": "guard.five"}


# ---------------------------------------------------------------- effective model

def _frontmatter_model(path: Path) -> Tuple[bool, Optional[str]]:
    """(file found, model from its frontmatter or None)."""
    try:
        # Only a regular file, only its head: a symlink to /dev/zero or a FIFO must not fill or block the hook.
        if not stat.S_ISREG(os.stat(path).st_mode):
            return False, None
        with open(path, "rb") as handle:
            text = handle.read(ROLE_FILE_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return False, None
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return True, None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, _, value = line.partition(":")
        if key.strip() == "model":
            value = value.strip().strip("'\"")
            return True, value or None
    return True, None


def _role_model(subagent_type: str, cwd: Optional[str], user_agents: Path) -> Tuple[bool, Optional[str]]:
    if "/" in subagent_type or subagent_type.startswith("."):
        return False, None
    # The hook's cwd follows `cd` in the session; CLAUDE_PROJECT_DIR (set for hooks) stays at the project root.
    project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
    candidates = ([Path(project) / ".claude" / "agents"] if project else []) + [user_agents]
    for directory in candidates:
        found, model = _frontmatter_model(directory / f"{subagent_type}.md")
        if found:
            return True, model
    return False, None


def main_session_model(transcript_path: Optional[str]) -> Optional[str]:
    """Model of the last assistant entry that is not <synthetic>, read from the end of the transcript."""
    if not transcript_path:
        return None
    try:
        with open(transcript_path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - TRANSCRIPT_TAIL_BYTES))
            tail = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    lines = tail.splitlines()
    if size > TRANSCRIPT_TAIL_BYTES and lines:
        lines = lines[1:]  # first line is cut
    for line in reversed(lines):
        if '"model"' not in line:
            continue
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):  # deep nesting raises RecursionError
            continue
        message = record.get("message") if isinstance(record, dict) else None
        model = message.get("model") if isinstance(message, dict) else None
        if isinstance(model, str) and model and model != SYNTHETIC_MODEL:
            return model
    return None


def effective_model(tool_input: Dict[str, Any], cwd: Optional[str], transcript_path: Optional[str],
                    user_agents: Path) -> Optional[str]:
    """Model the subagent will run with, or None if it cannot be determined."""
    model = tool_input.get("model") if isinstance(tool_input.get("model"), str) else None
    if not model:
        subagent_type = tool_input.get("subagent_type")
        subagent_type = subagent_type if isinstance(subagent_type, str) and subagent_type else "general-purpose"
        found, model = _role_model(subagent_type, cwd, user_agents)
        if found:
            model = model or "inherit"
        elif subagent_type in BUILTIN_MODELS:
            model = BUILTIN_MODELS[subagent_type]
        else:
            return None
    if model == "inherit":
        return main_session_model(transcript_path)
    return model


# ---------------------------------------------------------------- running subagents and log

def _subagent_state(transcript_path: Optional[str], now: float) -> Tuple[int, Set[str]]:
    """(running subagents from meta.json, every toolUseId that already has a meta.json)."""
    if not transcript_path:
        return 0, set()
    directory = Path(transcript_path).with_suffix("") / "subagents"
    running, known = 0, set()
    try:
        metas = list(directory.glob("agent-*.meta.json"))
    except OSError:
        return 0, set()
    for meta_path in metas:
        meta = read_json(meta_path)
        if not isinstance(meta, dict):
            continue
        if isinstance(meta.get("toolUseId"), str):
            known.add(meta["toolUseId"])
        if meta.get("finished") is True:
            continue
        log = meta_path.with_name(meta_path.name[: -len(".meta.json")] + ".jsonl")
        try:
            if now - log.stat().st_mtime <= RUNNING_TRANSCRIPT_SECONDS:
                running += 1
        except OSError:
            continue
    return running, known


def _prune(log: Path, entries: List[Dict[str, Any]], now: float) -> None:
    """Drop lines older than LOG_KEEP_DAYS, at most once a day (marker file)."""
    marker = log.with_name(log.name + ".pruned")
    try:
        if now - marker.stat().st_mtime < PRUNE_INTERVAL_SECONDS:
            return
    except OSError:
        pass
    keep = [e for e in entries if isinstance(e.get("ts"), (int, float)) and now - e["ts"] <= LOG_KEEP_SECONDS]
    tmp = log.with_name(log.name + ".tmp")
    tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep), encoding="utf-8")
    os.replace(tmp, log)
    marker.touch()
    os.utime(marker, (now, now))


Decision = Tuple[Optional[Dict[str, Any]], str]   # (hook output or None, label for the log)


def record_start(entry: Dict[str, Any], transcript_path: Optional[str], now: float,
                 decide: Callable[[int], Decision]) -> Optional[Dict[str, Any]]:
    """Count the subagents running besides this start, decide, append the start with its decision and prune.

    ``decide(running)`` returns (hook output, decision label); the label goes into the one log line of this start
    as ``decision``. Counting, deciding and appending are one locked section: parallel hooks of one message run
    at the same time, and the lock lets the second see the first. If the log cannot be used, the count from
    meta.json alone still decides (and nothing is logged).
    """
    running, known = _subagent_state(transcript_path, now)
    decided: List[Decision] = []

    def once(count: int) -> Decision:
        decision = decide(count)
        decided.append(decision)
        return decision

    try:
        return _count_decide_append(entry, known, now, running, once)[0]
    except OSError:
        return decided[0][0] if decided else decide(running)[0]


def _count_decide_append(entry: Dict[str, Any], known: Set[str], now: float, running: int,
                         decide: Callable[[int], Decision]) -> Decision:
    log = paths.guard_log_file()
    with locking.exclusive(log.with_name(log.name + ".lock")) as held:
        if not held:
            return decide(running)
        entries = read_jsonl(log)
        logged = sum(1 for e in entries
                       if e.get("session_id") == entry["session_id"]
                       and isinstance(e.get("ts"), (int, float)) and 0 <= now - e["ts"] <= LOGGED_START_SECONDS
                       and e.get("toolUseId") not in known and e.get("toolUseId") != entry["toolUseId"])
        result, label = decide(running + logged)
        entry["decision"] = label
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        _prune(log, entries + [entry], now)
    return result, label


# ---------------------------------------------------------------- decision

def _ask(reason: str) -> Dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                   "permissionDecisionReason": reason}}


def _hint(text: str) -> Dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}


def decide(state: Dict[str, Any], family: str, running: int, config: Config, t: Translator) -> Optional[Dict[str, Any]]:
    """Hook decision table for an already checked budget state."""
    if state.get("status") != "ok":
        return None
    windows = state.get("windows") or {}
    for key, entry in windows.items():
        if entry and entry.get("level") == STATUS_LIMITED:
            return _ask(t("guard.limited", window=t(_WINDOW_KEYS.get(key, key)), used=t.pct(entry.get("used_pct"))))
    week = windows.get("week")
    if week and week.get("level") == STATUS_EARLY:
        return None  # too early in the week for any forecast-based decision; only a reached limit counts
    key = state.get("tightest")
    entry = windows.get(key) if key else None
    if not entry:  # no window counts yet (budget.py leaves early windows out of tightest)
        return None
    facts = dict(window=t(_WINDOW_KEYS.get(key, key)), forecast=t.pct(entry.get("forecast_pct")),
                 factor=t.number(entry["factor"], 2) if isinstance(entry.get("factor"), (int, float)) else "-")
    if entry.get("level") == STATUS_EASE:
        if family in EXPENSIVE_FAMILIES:
            return _ask(t("guard.ask", reason=t("guard.reason_model", family=family), **facts))
        if running >= config.agent_parallel_threshold:
            return _ask(t("guard.ask", reason=t("guard.reason_parallel", count=running), **facts))
        return _hint(t("guard.hint_tight", **facts))
    if entry.get("hint"):
        return _hint(t("guard.hint_high", **facts))
    return None


def run(raw: str, now: Optional[float] = None, config: Optional[Config] = None,
        user_agents: Optional[Path] = None) -> str:
    """Hook output for one PreToolUse payload, or "" for no intervention. Never raises."""
    try:
        return _run(raw, now if now is not None else time.time(), config or load_config(),
                    user_agents or user_agents_dir())
    except Exception:  # noqa: BLE001 - fail open, silently
        return ""


def _unattended() -> bool:
    """Claude Code sets CLAUDE_CODE_SESSION_ATTENDED=0 for `claude -p`, 1 in an interactive session."""
    return os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0"


def user_agents_dir() -> Path:
    """User role files: under CLAUDE_CONFIG_DIR if Claude Code runs with one, else ~/.claude."""
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(config_dir).expanduser() if config_dir else Path.home() / ".claude") / "agents"


def _run(raw: str, now: float, config: Config, user_agents: Path) -> str:
    if not config.agent_guard_enabled or not raw.strip():
        return ""
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("tool_name") != "Agent":
        return ""
    tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    transcript = payload.get("transcript_path") if isinstance(payload.get("transcript_path"), str) else None
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    model = effective_model(tool_input, cwd, transcript, user_agents)
    family = model_family(model)
    state = budget.read_budget(now, config)
    windows = state.get("windows") or {}
    tightest = windows.get(state.get("tightest")) if state.get("tightest") else None
    if tightest:
        level = tightest.get("level")
    elif state.get("status") == "ok":
        level = (windows.get("week") or {}).get("level")  # no window counts yet: the week row says why
    else:
        level = state.get("status")
    entry = {"ts": now, "session_id": payload.get("session_id"), "toolUseId": payload.get("tool_use_id"),
             "subagent_type": tool_input.get("subagent_type"), "model": model, "family": family,
             "level": level,
             "factor": tightest.get("factor") if tightest else None}
    t = Translator(detect_language(config.language))

    def decide_start(running: int) -> Decision:
        result = decide(state, family, running, config, t)
        if not result:
            return None, "none"
        if result["hookSpecificOutput"].get("permissionDecision") != "ask":
            return result, "hint"
        if _unattended():
            # Measured: without a dialog (`claude -p`) ask refuses the start, so it falls back to a hint
            # (docs/adr/0007-the-guard-asks-never-denies-and-fails-open.md).
            return _hint(f'{result["hookSpecificOutput"]["permissionDecisionReason"]} {t("guard.unattended")}'), \
                "ask_unattended"
        return result, "ask"

    result = record_start(entry, transcript, now, decide_start)
    return json.dumps(result, ensure_ascii=False) if result else ""
