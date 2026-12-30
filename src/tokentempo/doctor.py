"""Setup check (`tokentempo doctor`): is everything wired that the budget for agents needs?

One check function per item. Each reads only what it needs and changes nothing. ``~/.claude.json`` holds foreign
data (histories, accounts, other servers): only the entry ``tokentempo`` of ``mcpServers`` is looked at, and no
other content ends up in a result.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__, budget, historycopy, ownentries, paths
from .config import Config, ConfigError, load_config, read_raw_config, valid_value
from .i18n import Translator
from .jsonio import read_json, read_jsonl, safe_text
from .ownership import copy_matches, is_guard_command, layout, own_level, plain_command, read_record, unquoted
from .sessionlogs import CLAUDE_CODE_RETENTION_DAYS, HISTORY_WEEKS, configured_retention_days
from .store import is_damaged

OK, WARNING, ERROR = "ok", "warning", "error"

# A missing hook is a warning: the guard is an offer, so an install without it must still end with exit 0.
# id -> {code: status}. Texts: doctor.<id>.<code> (finding) and doctor.<id>.<code>.fix (what to do, not for ok).
CODES: Dict[str, Dict[str, str]] = {
    "hook": {"ok": OK, "no_settings": ERROR, "missing": WARNING, "other_path": WARNING, "no_binary": ERROR},
    "permission": {"ok": OK, "missing": WARNING},
    "mcp": {"ok": OK, "missing": WARNING},
    "guard": {"ok": OK, "off": WARNING},
    "budget": {"ok": OK, "missing": WARNING, "stale": WARNING},
    "statusline": {"ok": OK, "missing": WARNING},
    "skill": {"ok": OK, "missing": WARNING},
    "log": {"ok": OK, "none": OK, "restart": WARNING},
    "retention": {"ok": OK, "missing": WARNING, "short": WARNING},
    "history": {"ok": OK, "damaged": WARNING, "failed": WARNING, "missing": WARNING, "stale": WARNING,
                "restarted": WARNING, "restored": WARNING, "no_copy": WARNING},
    "metering": {"ok": OK, "invalid": WARNING},
    "config": {"ok": OK, "damaged": WARNING, "no_object": WARNING, "invalid": WARNING, "typo": WARNING},
    "install": {"ok": OK, "missing": WARNING, "wrapper_missing": WARNING, "origin_removed": WARNING,
                "copy_stale": WARNING,
                "app_outdated": WARNING, "python_missing": WARNING, "no_python": ERROR},
    "config_dir": {"ok": OK, "unreachable": WARNING, "differs": WARNING, "unrecorded": WARNING},
}
CHECKS = tuple(CODES)
UNREADABLE = "unreadable"  # any check can end this way (see ``_run_check``); texts: doctor.unreadable[.fix]


@dataclass
class Context:
    home: Path
    claude_dir: Path
    now: float
    config: Config
    settings_path: Path
    settings: Optional[Dict[str, Any]]  # None: missing, unreadable or not an object

    @classmethod
    def build(cls, home: Optional[Path] = None, now: Optional[float] = None,
              config: Optional[Config] = None) -> "Context":
        home = Path(home) if home is not None else Path.home()
        claude_dir = paths.claude_dir(home)
        settings_path = claude_dir / "settings.json"
        settings = read_json(settings_path, default=None)
        return cls(home, claude_dir, time.time() if now is None else now, config or load_config(), settings_path,
                   settings if isinstance(settings, dict) else None)

    def binary(self) -> Path:
        return paths.data_dir() / "bin" / "tokentempo"


def _result(check: str, code: str, **detail: Any) -> Dict[str, Any]:
    return {"id": check, "status": CODES[check][code], "code": code, "detail": detail}


def _agent_hook_commands(settings: Dict[str, Any]) -> List[str]:
    """Commands of PreToolUse hooks whose matcher names Agent (a wildcard matcher does not count)."""
    entries = (settings.get("hooks") or {}).get("PreToolUse") if isinstance(settings.get("hooks"), dict) else None
    commands: List[str] = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("matcher"), str):
            continue
        if "Agent" not in entry["matcher"].split("|"):
            continue
        for hook in entry.get("hooks") if isinstance(entry.get("hooks"), list) else []:
            if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                commands.append(hook["command"])
    return commands


def _hook_registered(ctx: Context) -> bool:
    return ctx.settings is not None and any(is_guard_command(c) for c in _agent_hook_commands(ctx.settings))


def check_hook(ctx: Context) -> Dict[str, Any]:
    if ctx.settings is None:
        return _result("hook", "no_settings", path=str(ctx.settings_path))
    commands = [c for c in _agent_hook_commands(ctx.settings) if is_guard_command(c)]
    if not commands:
        return _result("hook", "missing")
    binary = ctx.binary()
    # setup quotes the path for bash ('it'\''s'): compare without the quoting
    plain = [plain_command(c, ctx.home) for c in commands]
    if not any(unquoted(str(binary)) in c for c in plain):
        return _result("hook", "other_path", binary=str(binary))
    if not (binary.is_file() and os.access(binary, os.X_OK)):
        return _result("hook", "no_binary", binary=str(binary))
    return _result("hook", "ok")


def check_permission(ctx: Context) -> Dict[str, Any]:
    permissions = (ctx.settings or {}).get("permissions")
    allow = permissions.get("allow") if isinstance(permissions, dict) else None
    for entry in allow if isinstance(allow, list) else []:
        if not isinstance(entry, str):
            continue
        if entry == "Bash" or (entry.startswith("Bash(") and "bin/tokentempo" in entry and "budget --json" in entry):
            return _result("permission", "ok")
    return _result("permission", "missing")


def _mcp_scope(ctx: Context) -> Optional[str]:
    """'user' or 'project' if ``mcpServers.tokentempo`` exists; nothing else of the file is kept."""
    data = read_json(paths.claude_json_file(ctx.claude_dir, ctx.home), default=None)
    if not isinstance(data, dict):
        return None
    servers = data.get("mcpServers")
    if isinstance(servers, dict) and "tokentempo" in servers:
        return "user"
    projects = data.get("projects")
    for project in projects.values() if isinstance(projects, dict) else []:
        servers = project.get("mcpServers") if isinstance(project, dict) else None
        if isinstance(servers, dict) and "tokentempo" in servers:
            return "project"
    return None


def check_mcp(ctx: Context) -> Dict[str, Any]:
    scope = _mcp_scope(ctx)
    return _result("mcp", "ok", scope=scope) if scope else _result("mcp", "missing")


def check_guard(ctx: Context) -> Dict[str, Any]:
    return _result("guard", "ok" if ctx.config.agent_guard_enabled else "off")


def check_budget(ctx: Context) -> Dict[str, Any]:
    if read_json(paths.budget_file(), default=None) is None:
        return _result("budget", "missing")
    data = budget.read_budget(ctx.now, ctx.config)
    if data.get("status") != "ok":
        return _result("budget", "stale", minutes=ctx.config.stale_after_minutes)
    return _result("budget", "ok", age=max(0.0, ctx.now - float(data["observed_at"])))


def check_statusline(ctx: Context) -> Dict[str, Any]:
    line = (ctx.settings or {}).get("statusLine")
    command = line.get("command") if isinstance(line, dict) else None
    # Ours as ``setup`` sees it (all three levels of ``own_level``); a chained previous statusline sits in
    # config.json, ours stays the entry in settings.json. A foreign command that merely names tokentempo is foreign.
    lay = layout(ctx.home)
    wrote = (read_record(lay) or {}).get("wrote")
    wrote_command = wrote.get("statusline") if isinstance(wrote, dict) else None
    if isinstance(command, str) and own_level(
            command, lay, wrote_command if isinstance(wrote_command, str) else None) is not None:
        return _result("statusline", "ok")
    return _result("statusline", "missing")


def check_skill(ctx: Context) -> Dict[str, Any]:
    link = ctx.claude_dir / "skills" / "tokentempo"
    return _result("skill", "ok" if link.exists() else "missing")  # exists() follows the link: a dangling one is missing


def _app_version(ctx: Context) -> Optional[str]:
    """``CFBundleShortVersionString`` of the app copy in ``~/Applications``; None if absent or unreadable."""
    import plistlib  # late: only this check needs it, and doctor is loaded by every command

    try:
        with open(layout(ctx.home).bundle / "Contents" / "Info.plist", "rb") as handle:
            data = plistlib.load(handle)
    except Exception:  # noqa: BLE001 - a broken or missing plist is just "no version" (expat raises its own type)
        return None
    version = data.get("CFBundleShortVersionString") if isinstance(data, dict) else None
    return version if isinstance(version, str) and version else None


_WRAPPER_LOOP = re.compile(r"^for PY in (.*); do$", re.MULTILINE)
_QUOTED = re.compile(r'"((?:\\.|[^"\\])*)"')


def _wrapper_pythons(wrapper: Path) -> Optional[List[str]]:
    """The interpreters the wrapper tries, in order (its ``for PY in`` line); None if it cannot be read that way."""
    try:
        text = wrapper.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    match = _WRAPPER_LOOP.search(text)
    if not match:
        return None  # a wrapper from before 0.2.0 has no such line
    found = [re.sub(r"\\(.)", r"\1", item) for item in _QUOTED.findall(match.group(1))]
    return found or None


def _runnable(path: str) -> bool:
    return Path(path).is_file() and os.access(path, os.X_OK)


def check_install(ctx: Context) -> Dict[str, Any]:
    """The install record: origin, the core the wrapper starts, a stale fallback copy, an app that lags the core."""
    record = read_json(paths.data_dir() / "install.json", default=None)
    if not isinstance(record, dict):
        return _result("install", "missing")
    wrapper = layout(ctx.home).wrapper
    if not _runnable(str(wrapper)):  # without the wrapper the statusline shows nothing, whatever else is fine
        return _result("install", "wrapper_missing", wrapper=str(wrapper))
    candidates = _wrapper_pythons(wrapper)
    chosen = next((p for p in candidates if _runnable(p)), "") if candidates else ""
    remembered = record.get("python")
    origin = record.get("origin")
    kind = origin if origin in ("clone", "homebrew") else "unknown"
    recorded = record.get("origin_path")
    core = "copy"  # what the wrapper starts: the Homebrew origin while it is there, else the copy
    if candidates and not chosen:  # nothing runs at all, so this comes before every other note
        return _result("install", "no_python", origin=kind, core=core)
    if kind == "homebrew" and isinstance(recorded, str) and recorded:
        base = Path(recorded)
        if not (base / "src" / "cli.py").is_file():
            return _result("install", "origin_removed", origin=kind, core=core)
        core = "origin"
        if not copy_matches(base, paths.data_dir() / "app"):
            return _result("install", "copy_stale", origin=kind, core=core)
    if chosen and isinstance(remembered, str) and remembered and not _runnable(remembered):
        return _result("install", "python_missing", origin=kind, core=core, python=chosen, remembered=remembered)
    app_version = _app_version(ctx)
    if app_version is not None and app_version != __version__:
        return _result("install", "app_outdated", origin=kind, core=core, app_version=app_version,
                       core_version=__version__)
    return _result("install", "ok", origin=kind, core=core, python=chosen)


def check_config_dir(ctx: Context) -> Dict[str, Any]:
    """Can the noted folder of Claude Code be read, and does this session use the same one?"""
    noted, env = paths.remembered_claude_dir(ctx.home), paths.env_claude_dir()
    if noted is not None and not paths.reachable(noted):
        return _result("config_dir", "unreachable", path=safe_text(noted))
    if env is not None and noted is None:
        return _result("config_dir", "unrecorded", variable=safe_text(env))
    if env is not None and os.path.realpath(env) != os.path.realpath(noted):
        return _result("config_dir", "differs", path=safe_text(noted), variable=safe_text(env))
    return _result("config_dir", "ok", path=safe_text(ctx.claude_dir))


def check_retention(ctx: Context) -> Dict[str, Any]:
    """Does Claude Code keep the session logs as long as the cold start reads them?"""
    days = configured_retention_days(ctx.settings)
    needed = HISTORY_WEEKS * 7
    if days is None:
        return _result("retention", "missing", days=CLAUDE_CODE_RETENTION_DAYS,
                       weeks=CLAUDE_CODE_RETENTION_DAYS // 7, history=HISTORY_WEEKS, needed=needed)
    if days < needed:
        return _result("retention", "short", days=days, weeks=days // 7, history=HISTORY_WEEKS, needed=needed)
    return _result("retention", "ok", days=days)


def check_history(ctx: Context) -> Dict[str, Any]:
    """Is the history whole and current? The stored error text stays out of the output."""
    if is_damaged(paths.database_file()):  # first: it is why the collection fails
        return _result("history", "damaged")
    state = read_json(paths.collector_state_file(), default=None)
    if isinstance(state, dict) and state.get("bootstrap_error"):
        return _result("history", "failed")
    history = read_json(paths.session_history_file(), default=None)
    if not isinstance(history, dict):
        return _result("history", "missing")
    written = history.get("generated_at")
    # The collector writes it once an hour; a day covers a Mac that was asleep overnight.
    current = isinstance(written, (int, float)) and ctx.now - written <= 86400
    if not current:
        return _result("history", "stale")
    restored = state.get(historycopy.NOTE) if isinstance(state, dict) else None
    at = restored.get("at") if isinstance(restored, dict) else None
    if isinstance(at, (int, float)) and ctx.now - at <= 7 * 86400:
        return _result("history", "restored" if restored.get("from_copy") else "restarted", last=at,
                       damaged=paths.history_damaged_file().exists())
    copy = paths.history_copy_file()
    if historycopy.has_collected(paths.database_file()):
        try:
            age = ctx.now - copy.stat().st_mtime
        except FileNotFoundError:
            return _result("history", "no_copy")
        if age > 86400:
            return _result("history", "no_copy")
    return _result("history", "ok")


def check_metering(ctx: Context) -> Dict[str, Any]:
    """Can the user's own entries be read? A damaged file counts for nothing, without any other sign."""
    return _result("metering", "invalid" if ownentries.load() is None else "ok")


_TYPO_CUTOFF = 0.85  # likeness from which an unknown key counts as a misspelled setting (difflib ratio)
_KEY_LENGTH = 40
_KEYS_NAMED = 3


def _key_name(key: str) -> str:
    """A key of the file as it may be shown: no control characters, no lone surrogates, not too long."""
    text = safe_text(key).encode("utf-8", "replace").decode("utf-8")
    return text if len(text) <= _KEY_LENGTH else text[:_KEY_LENGTH] + "\u2026"


def check_config(ctx: Context) -> Dict[str, Any]:
    """Does config.json say what the user meant? Only key names end up in the result, never a value."""
    try:
        raw = read_raw_config()
    except ConfigError as exc:
        if exc.reason == "unreadable":
            raise
        return _result("config", exc.reason, line=exc.line, column=exc.column)
    names = [spec.name for spec in fields(Config)]
    invalid = [name for name in names if name in raw and valid_value(name, raw[name]) is None]
    if invalid:
        return _result("config", "invalid", keys=invalid, names_off="collect_names" in invalid)
    import difflib  # late: only this check needs it, and doctor is loaded by every command

    typos = []
    for key in raw:
        close = [] if key in names else difflib.get_close_matches(key, names, n=1, cutoff=_TYPO_CUTOFF)
        if close:
            typos.append((_key_name(key), close[0]))
    return _result("config", "typo", keys=typos) if typos else _result("config", "ok")


def _last_log_ts() -> Optional[float]:
    stamps = [e["ts"] for e in read_jsonl(paths.guard_log_file())
              if isinstance(e.get("ts"), (int, float)) and not isinstance(e.get("ts"), bool)]
    return max(stamps) if stamps else None


def check_log(ctx: Context) -> Dict[str, Any]:
    last = _last_log_ts()
    if ctx.config.agent_guard_enabled and _hook_registered(ctx):
        try:
            changed = ctx.settings_path.stat().st_mtime
        except OSError:
            changed = None
        if last is None or (changed is not None and last < changed):
            return _result("log", "restart", last=last)
    if last is None:
        return _result("log", "none")
    return _result("log", "ok", last=last)


_CHECK_FUNCTIONS = {"hook": check_hook, "permission": check_permission, "mcp": check_mcp, "guard": check_guard,
                    "budget": check_budget, "statusline": check_statusline, "skill": check_skill, "log": check_log,
                    "retention": check_retention, "history": check_history, "metering": check_metering,
                    "config": check_config,
                    "install": check_install, "config_dir": check_config_dir}


def _run_check(name: str, ctx: Context) -> Dict[str, Any]:
    """One check; whatever it cannot read or show ends as an error without any content of the file."""
    try:
        result = _CHECK_FUNCTIONS[name](ctx)
        last = result["detail"].get("last")
        if last is not None:
            time.localtime(last)  # a stamp the clock cannot show would fail later, when the text is made
        return result
    except (OSError, ValueError, OverflowError, RecursionError):
        return {"id": name, "status": ERROR, "code": UNREADABLE, "detail": {}}


def run(home: Optional[Path] = None, now: Optional[float] = None, config: Optional[Config] = None) -> Dict[str, Any]:
    """All checks plus the overall status (the worst one)."""
    ctx = Context.build(home, now, config)
    checks = [_run_check(name, ctx) for name in CHECKS]
    overall = ERROR if any(c["status"] == ERROR for c in checks) else WARNING if any(
        c["status"] == WARNING for c in checks) else OK
    return {"version": 1, "status": overall, "checks": checks}


def message_keys() -> List[str]:
    """Every translation key the texts need (for the test that both languages have them)."""
    keys = ["doctor.check", "doctor.status", "doctor.finding", "doctor.fix", "doctor.summary.ok",
            "doctor.summary.warning", "doctor.summary.error", "doctor.s.ok", "doctor.s.warning", "doctor.s.error",
            f"doctor.{UNREADABLE}", f"doctor.{UNREADABLE}.fix"]
    for check, codes in CODES.items():
        keys.append(f"doctor.name.{check}")
        for code, status in codes.items():
            keys.append(f"doctor.{check}.{code}")
            if (check, code) == ("install", "ok"):
                keys.append("doctor.install.ok.python")
            if status != OK:
                keys.append(f"doctor.{check}.{code}.fix")
    keys += ["doctor.history.restored.file", "doctor.history.restarted.file"]
    keys += ["doctor.config.invalid.many", "doctor.config.typo.many", "doctor.config.names_off",
             "doctor.config.typo.pair", "doctor.config.more"]
    return keys


def _key_list(t: Translator, items: List[str]) -> str:
    text = ", ".join(items[:_KEYS_NAMED])
    return text if len(items) <= _KEYS_NAMED else f"{text} {t('doctor.config.more', count=len(items) - _KEYS_NAMED)}"


def _text(t: Translator, check: Dict[str, Any], suffix: str = "") -> str:
    detail = dict(check["detail"])
    last = detail.get("last")
    detail["when"] = t.when(last) if isinstance(last, (int, float)) else ""
    if "age" in detail:
        detail["age"] = t.duration(detail["age"])
    if check["code"] == UNREADABLE:
        return t(f"doctor.{UNREADABLE}{suffix}")
    key = f"doctor.{check['id']}.{check['code']}"
    if "damaged" in detail:  # name the file set aside only while it is there
        detail["file"] = t(f"{key}.file") + " " if detail["damaged"] else ""
    if key == "doctor.install.ok" and detail.get("python"):
        key += ".python"  # the wrapper's interpreter is known (a wrapper before 0.2.0 does not tell)
    if check["id"] == "config" and check["code"] in ("invalid", "typo"):
        items = detail["keys"]
        if check["code"] == "typo":
            items = [t("doctor.config.typo.pair", name=name, meant=meant) for name, meant in items]
        if len(items) > 1 and not suffix:
            key += ".many"
        detail["keys"] = _key_list(t, items)
        detail["note"] = t("doctor.config.names_off") if detail.get("names_off") else ""
    return t(key + suffix, **detail)


def localized(data: Dict[str, Any], t: Translator) -> Dict[str, Any]:
    """The result with ``message`` and ``fix`` texts in the language of ``t`` (fix only when not ok)."""
    checks = []
    for check in data["checks"]:
        item = {"id": check["id"], "status": check["status"], "code": check["code"],
                "message": _text(t, check)}
        if check["status"] != OK:
            item["fix"] = _text(t, check, ".fix")
        checks.append(item)
    return {"version": data["version"], "status": data["status"], "checks": checks}


def format_table(data: Dict[str, Any], t: Translator) -> str:
    from .costs import table_lines
    items = localized(data, t)["checks"]
    rows = [[t(f"doctor.name.{c['id']}"), t(f"doctor.s.{c['status']}"), c["message"]] for c in items]
    lines = table_lines([t("doctor.check"), t("doctor.status"), t("doctor.finding")], rows, t)
    fixes = [f"- {t('doctor.name.' + c['id'])}: {c['fix']}" for c in items if "fix" in c]
    if fixes:
        lines += ["", t("doctor.fix")] + fixes
    return "\n".join(lines + ["", t(f"doctor.summary.{data['status']}")])
