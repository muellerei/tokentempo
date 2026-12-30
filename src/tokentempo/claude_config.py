"""The entries ``setup`` writes into files of Claude Code (statusline, hook, MCP server, skill link) and takes out again.

Separate from ``installer`` because ``teardown`` removes only what the install record's ``wrote`` names: an equivalent
entry that setup did not write stays. Every change keeps the rest of the file as it was.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import shlex
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union

from . import paths
from .config import ConfigError, read_raw_config
from .jsonio import read_json, safe_text, write_atomic
from .ownership import Layout, hook_level, is_guard_command, mcp_level, own_level, squote, wrote_of
from .steps import Line, Runner, info


# ---------------------------------------------------------------- JSON files of foreign tools (settings, config)

def load_json_file(path: Path) -> Dict[str, Any]:
    """The object in ``path``; a missing or empty file is ``{}``. Raises ValueError when it is no JSON object."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    if not text.strip():
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def save_json_file(path: Path, data: Dict[str, Any]) -> bool:
    """Write atomically, keeping the key order and the file mode; False (file untouched) when nothing changes."""
    try:
        if load_json_file(path) == data:
            return False
    except (OSError, ValueError):
        pass
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        mode = 0o644
    write_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", mode=mode)
    return True


def _load_settings(lay: Layout, label: str) -> Tuple[Optional[Dict[str, Any]], Optional[Line]]:
    """(settings, None), or (None, the failed line) when the file is no JSON object; the caller leaves it alone."""
    try:
        return load_json_file(lay.settings), None
    except (OSError, ValueError):
        return None, Line(label, "failed", f"{lay.settings} is not a valid JSON object, left unchanged")


def _statusline_command(settings: Dict[str, Any]) -> str:
    line = settings.get("statusLine")
    command = line.get("command") if isinstance(line, dict) else None
    return command if isinstance(command, str) else ""


def legacy_statusline(lay: Layout) -> Optional[str]:
    """Return the existing legacy command, an empty string if absent, or None if settings are unreadable."""
    settings, _ = _load_settings(lay, "statusline")
    if settings is None:
        return None
    command = _statusline_command(settings)
    return command if command and own_level(command, lay, None) == 1 else ""


def step_statusline(lay: Layout, dry_run: bool, takeover: Union[bool, str],
                    wrote: Dict[str, Any]) -> Tuple[Line, Optional[str]]:
    """Returns the output line and the command to remember in ``wrote`` (None: leave ``wrote`` alone)."""
    settings, failed = _load_settings(lay, "statusline")
    if settings is None:
        return failed, None
    command = f"{squote(str(lay.wrapper))} statusline"
    existing = _statusline_command(settings)
    level = own_level(existing, lay, wrote.get("statusline")) if existing else None
    if level in (1, 2):
        adopt = level == 1 and (takeover is True or takeover == existing)
        return Line("statusline", "unchanged"), existing if adopt else None
    chained = ""
    verb = "write"
    if level == 3:
        verb = "replace"
    elif existing:
        chained = existing
    note = f"chained: {safe_text(chained)}" if chained else ""
    if dry_run:
        return Line("statusline", f"would {verb}", note), None
    try:
        if chained:
            # The strict reader: an empty file says nothing about collect_names, filling it would switch them on.
            try:
                config = read_raw_config(lay.config)
            except ConfigError as exc:
                return Line("statusline", "failed",
                            f"{lay.config} is not a valid JSON object ({safe_text(exc)}), left unchanged"), None
            config["chain_statusline_command"] = chained
            save_json_file(lay.config, config)
        original = copy.deepcopy(settings)
        settings["statusLine"] = {"type": "command", "command": command, "padding": 0}
        if settings != original:
            _backup_settings(lay)
            save_json_file(lay.settings, settings)
    except (OSError, ValueError) as exc:
        return Line("statusline", "failed", safe_text(exc)), None
    return Line("statusline", "ok", note), command


# ---------------------------------------------------------------- hook, MCP server, skill link

HOOK_TIMEOUT = 3
MCP_NOTE = ("note: the MCP server gives every connected agent the project paths and branch names of your projects "
            "with token sums (no message content); register with --scope project or local if you do not want that "
            "for every session")


def guard_command(lay: Layout) -> str:
    """The hook command of ``docs/installation.md``."""
    return f'B={squote(str(lay.wrapper))}; [ -x "$B" ] || exit 0; "$B" guard || exit 0'


def _agent_hooks(settings: Dict[str, Any]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """(entry, hook) of every command hook in a PreToolUse entry whose matcher names Agent."""
    hooks = settings.get("hooks")
    entries = hooks.get("PreToolUse") if isinstance(hooks, dict) else None
    found = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("matcher"), str):
            continue
        if "Agent" not in entry["matcher"].split("|") or not isinstance(entry.get("hooks"), list):
            continue
        found += [(entry, hook) for hook in entry["hooks"]
                  if isinstance(hook, dict) and isinstance(hook.get("command"), str)]
    return found


def _hooks_shape_ok(settings: Dict[str, Any]) -> bool:
    hooks = settings.get("hooks")
    return hooks is None or (isinstance(hooks, dict) and isinstance(hooks.get("PreToolUse", []), list))


def _backup_settings(lay: Layout) -> None:
    """Keeps the first backup: it holds the state before tokentempo touched the file, the one to go back to."""
    backup = lay.settings.with_name(lay.settings.name + ".bak-tokentempo")
    if lay.settings.exists() and not backup.exists():
        shutil.copy2(lay.settings, backup)


def step_guard(lay: Layout, dry_run: bool, wrote: Dict[str, Any]) -> Tuple[Line, Optional[str]]:
    """Returns the line and the command to remember in ``wrote`` (None: leave ``wrote`` alone)."""
    settings, failed = _load_settings(lay, "hook")
    if settings is None:
        return failed, None
    if not _hooks_shape_ok(settings):
        return Line("hook", "failed", f"hooks in {lay.settings} has an unexpected shape, left unchanged"), None
    found = [(hook, hook_level(hook["command"], lay, wrote.get("hook"))) for _, hook in _agent_hooks(settings)]
    if any(level in (1, 2) for _, level in found):
        return Line("hook", "unchanged"), None
    moved = next((hook for hook, level in found if level == 3), None)
    verb = "replace" if moved is not None else "write"
    if dry_run:
        return Line("hook", f"would {verb}"), None
    command = guard_command(lay)
    if moved is not None:
        moved["command"] = command
    else:
        hooks = settings.get("hooks")
        if hooks is None:
            hooks = settings["hooks"] = {}
        hooks.setdefault("PreToolUse", []).append(
            {"matcher": "Agent", "hooks": [{"type": "command", "timeout": HOOK_TIMEOUT, "command": command}]})
    try:
        _backup_settings(lay)
        save_json_file(lay.settings, settings)
    except OSError as exc:
        return Line("hook", "failed", safe_text(exc)), None
    return Line("hook", "ok"), command


def step_guard_teardown(lay: Layout, dry_run: bool, record: Optional[Dict[str, Any]]) -> Line:
    settings, failed = _load_settings(lay, "hook")
    if settings is None:
        return failed
    wrote = wrote_of(record).get("hook")
    found = [(entry, hook, hook_level(hook["command"], lay, wrote)) for entry, hook in _agent_hooks(settings)]
    # Only a hook word for word like the one setup wrote is ours; an equivalent one from someone else stays.
    ours = [(entry, hook) for entry, hook, _ in found if wrote and hook["command"] == wrote]
    if not ours:
        # Nothing of ours is left; an equivalent or foreign guard hook is still not ours to touch.
        foreign = any(level in (1, 2) or (wrote and is_guard_command(hook["command"])) for _, hook, level in found)
        return Line("hook", "kept", "not ours") if foreign else Line("hook", "unchanged")
    if dry_run:
        return Line("hook", "would remove")
    hooks = settings["hooks"]
    for entry, hook in ours:
        entry["hooks"].remove(hook)
        if not entry["hooks"]:
            hooks["PreToolUse"].remove(entry)
    if not hooks["PreToolUse"]:
        del hooks["PreToolUse"]
    if not hooks:
        del settings["hooks"]
    try:
        save_json_file(lay.settings, settings)
    except OSError as exc:
        return Line("hook", "failed", safe_text(exc))
    return Line("hook", "ok")


def _mcp_entry(file: Path) -> Any:
    """The user-scope entry ``tokentempo`` of ``mcpServers`` (anything else of the file is never looked at)."""
    data = read_json(file, default=None)
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    return servers.get("tokentempo") if isinstance(servers, dict) else None


def _variable_of(lay: Layout) -> Optional[Path]:
    """The CLAUDE_CONFIG_DIR the sessions of ``lay`` run with, None if they run without it."""
    return lay.claude if paths.needs_variable(lay.claude, lay.home) else None


@contextlib.contextmanager
def _claude_folder(folder: Optional[Path]) -> Iterator[None]:
    """``claude`` writes where its variable points: set it to ``folder`` while it runs, for None take it away."""
    before = os.environ.get("CLAUDE_CONFIG_DIR")
    if folder is not None:
        os.environ["CLAUDE_CONFIG_DIR"] = str(folder)
    else:
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = before


def _by_hand(lay: Layout, folder: Optional[Path], command: List[str]) -> str:
    """A ``claude`` command for the user to run with the variable set to ``folder``, for None without it.

    A shell may not know the folder, or have the variable set where the command must run without it.
    """
    line = shlex.join(command)
    if folder is not None:
        return f"CLAUDE_CONFIG_DIR={safe_text(shlex.quote(str(folder)))} {line}"
    # A ``.claude.json`` in the folder shows that a shell has run ``claude`` with the variable.
    exported = _variable_of(lay) is not None or (lay.claude / ".claude.json").is_file()
    return f"env -u CLAUDE_CONFIG_DIR {line}" if exported else line


def _mcp_add(lay: Layout) -> List[str]:
    return ["claude", "mcp", "add", "--scope", "user", "tokentempo", "--", str(lay.wrapper), "mcp"]


MCP_REMOVE = ["claude", "mcp", "remove", "--scope", "user", "tokentempo"]


def _foreign_mcp_note(lay: Layout, entry: Any) -> str:
    """What the foreign entry runs (``command`` and ``args`` only, ``env`` can hold keys) and how to switch."""
    fields = entry if isinstance(entry, dict) else {}
    command, args = fields.get("command"), fields.get("args")
    what = "the entry"
    if isinstance(command, str):
        rest = [a for a in args if isinstance(a, str)] if isinstance(args, list) else []
        what = f"the entry runs {safe_text(shlex.join([command] + rest))}"
    remove = _by_hand(lay, _variable_of(lay), MCP_REMOVE)
    return f"{what}; to use this installation instead run: {remove}, then tokentempo setup --mcp"


def step_mcp(lay: Layout, dry_run: bool, runner: Runner) -> Tuple[List[Line], bool]:
    """Returns the lines and whether setup wrote the entry (for ``wrote``)."""
    folder = _variable_of(lay)
    entry = _mcp_entry(paths.claude_json_file(lay.claude, lay.home))
    level = mcp_level(entry, lay) if entry is not None else None
    if entry is not None and level is None:
        return [Line("mcp", "kept", "not ours"), info(_foreign_mcp_note(lay, entry))], False
    if level == 1:
        return [Line("mcp", "unchanged"), info(MCP_NOTE)], False
    if runner(["claude", "--version"])[0] == 127:
        return [Line("mcp", "skipped", f"claude not found in PATH; run: {_by_hand(lay, folder, _mcp_add(lay))}")], False
    if dry_run:
        return [Line("mcp", "would replace" if level == 3 else "would write"), info(MCP_NOTE)], False
    with _claude_folder(folder):
        if level == 3 and runner(MCP_REMOVE)[0] != 0:
            return [Line("mcp", "failed", "claude mcp remove failed for the entry at the old place")], False
        code = runner(_mcp_add(lay))[0]
    if code != 0:
        return [Line("mcp", "failed", f"claude mcp add exited with {code}")], False
    return [Line("mcp", "ok"), info(MCP_NOTE)], True


def step_mcp_teardown(lay: Layout, dry_run: bool, runner: Runner, record: Optional[Dict[str, Any]]) -> Line:
    # Sessions with the variable and without it do not see each other's list: ours can be in both.
    places = {lay.home / ".claude.json": None}
    places.setdefault(lay.claude / ".claude.json", lay.claude)
    found = [(file, folder, _mcp_entry(file)) for file, folder in places.items()]
    found = [(file, folder, entry) for file, folder, entry in found if entry is not None]
    if not found:
        return Line("mcp", "unchanged")
    ours = [(file, folder) for file, folder, entry in found if mcp_level(entry, lay) == 1]
    if wrote_of(record).get("mcp") is not True or not ours:
        return Line("mcp", "kept", "not ours")
    if dry_run:
        return Line("mcp", "would remove")
    by_hand: List[str] = []
    failed = 0
    for file, folder in ours:
        if _mcp_entry(file) is None:  # a link to the file that the entry was just removed from
            continue
        with _claude_folder(folder):
            code = runner(MCP_REMOVE)[0]
        if code == 127:
            by_hand.append(_by_hand(lay, folder, MCP_REMOVE))
        elif code != 0:
            failed = code
    if failed:
        return Line("mcp", "failed", f"claude mcp remove exited with {failed}")
    if by_hand:
        return Line("mcp", "warning", f"claude not found in PATH; run: {'; '.join(by_hand)}")
    return Line("mcp", "ok")


def skill_link_path(lay: Layout) -> Path:
    return lay.claude / "skills" / "tokentempo"


def _link_target(link: Path) -> Optional[str]:
    try:
        return os.readlink(link)
    except OSError:
        return None


def step_skill_link(lay: Layout, dry_run: bool, wrote: Dict[str, Any]) -> Tuple[Line, Optional[str]]:
    """``~/.claude/skills/tokentempo`` is a link to the skill in the copy. Returns the line and the target."""
    link = skill_link_path(lay)
    target = str(lay.app / "skills" / "tokentempo")
    current = _link_target(link)
    replace = False
    if current is not None:
        if current == target:
            return Line("skill link", "unchanged"), None
        if current != wrote.get("skill_link"):
            return Line("skill link", "kept", "not ours"), None
        replace = True  # ours, from an earlier data folder
    elif os.path.lexists(link):
        return Line("skill link", "kept", "not ours"), None
    if dry_run:
        return Line("skill link", "would replace" if replace else "would write"), None
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(link.parent))
        os.close(fd)
        os.unlink(tmp)
        os.symlink(target, tmp)
        os.replace(tmp, link)
    except OSError as exc:
        return Line("skill link", "failed", safe_text(exc)), None
    return Line("skill link", "ok"), target


def step_skill_link_teardown(lay: Layout, dry_run: bool, record: Optional[Dict[str, Any]]) -> Line:
    link = skill_link_path(lay)
    current = _link_target(link)
    if current is None:
        return Line("skill link", "kept", "not ours") if os.path.lexists(link) else Line("skill link", "unchanged")
    wrote = wrote_of(record).get("skill_link")
    if not wrote or current != wrote:
        return Line("skill link", "kept", "not ours")
    if dry_run:
        return Line("skill link", "would remove")
    try:
        link.unlink()
    except OSError as exc:
        return Line("skill link", "failed", safe_text(exc))
    return Line("skill link", "ok")


def step_statusline_teardown(lay: Layout, dry_run: bool, record: Optional[Dict[str, Any]]) -> Line:
    settings, failed = _load_settings(lay, "statusline")
    if settings is None:
        return failed
    existing = _statusline_command(settings)
    if not existing:
        return Line("statusline", "unchanged")
    wrote = wrote_of(record).get("statusline")
    legacy = record.get("legacy_statusline") if record and record.get("statusline_pending") is True else None
    uses_wrapper = own_level(existing, lay, None) == 1
    owned = existing == (wrote or legacy) if record is not None else uses_wrapper
    if not owned:
        if uses_wrapper:
            action = "remove the entry or restore the command setup recorded" if wrote or legacy else "remove the entry"
            return Line("statusline", "failed", f"statusLine in {lay.settings} still calls the installed wrapper. "
                                                f"Before retrying teardown, {action}.")
        return Line("statusline", "kept", "not ours")
    try:
        chained = load_json_file(lay.config).get("chain_statusline_command", "")
    except (OSError, ValueError):
        chained = ""
    if not (isinstance(chained, str) and chained):
        chained = ""
    note = f"restored: {safe_text(chained)}" if chained else ""
    if dry_run:
        return Line("statusline", "would remove", note)
    if chained:
        settings["statusLine"] = {"type": "command", "command": chained, "padding": 0}
    else:
        settings.pop("statusLine", None)
    try:
        save_json_file(lay.settings, settings)
    except OSError as exc:
        return Line("statusline", "failed", safe_text(exc))
    return Line("statusline", "ok", note)
