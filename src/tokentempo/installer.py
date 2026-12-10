"""Setup and teardown of tokentempo for the logged-in user (``tokentempo setup`` / ``tokentempo teardown``).

One function per step. Everything the steps touch comes in as a parameter: the places (``Layout``), the runner for
``launchctl``, ``pgrep`` and the app, the owner and the admin group for the trust check, the Python candidates and
the history builder. Nothing here creates the data folder on its own: ``paths.data_dir()`` does, so the planning
code uses ``paths.data_path()`` and a ``--dry-run`` leaves no trace.
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import doctor, locking, paths
from .jsonio import read_json, safe_text, write_json_atomic

LABEL = "io.github.muellerei.tokentempo.collector"
APP_ID = "io.github.muellerei.tokentempo"
ADMIN_GID = 80  # macOS group "admin": Homebrew's own folders are group writable for it
RECORD_VERSION = 1
PYTHON_CANDIDATES = ("/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3")
# What a copy and an origin consist of (relative to the origin or to ``app/``).
COPY_PARTS = ("src/cli.py", "src/tokentempo", "skills")
UNREGISTER_HINT = ("could not unregister the login item; remove TokenTempo under System Settings > General > "
                   "Login Items")
UNREGISTER_SECONDS = 5.0

Runner = Callable[..., Tuple[int, str]]


# ---------------------------------------------------------------- places and output

@dataclass(frozen=True)
class Layout:
    home: Path
    data: Path
    claude: Path

    @property
    def app(self) -> Path:
        return self.data / "app"

    @property
    def wrapper(self) -> Path:
        return self.data / "bin" / "tokentempo"

    @property
    def record(self) -> Path:
        return self.data / "install.json"

    @property
    def lock(self) -> Path:
        return self.data / "setup.lock"

    @property
    def config(self) -> Path:
        return self.data / "config.json"

    @property
    def database(self) -> Path:
        return self.data / "history.sqlite3"

    @property
    def history(self) -> Path:
        return self.data / "session_history.json"

    @property
    def plist(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"

    @property
    def settings(self) -> Path:
        return self.claude / "settings.json"

    bundle_name = "TokenTempo.app"

    @property
    def bundle(self) -> Path:
        return self.home / "Applications" / self.bundle_name

    @property
    def app_folders(self) -> List[Path]:
        """What the Mac app keeps itself, by bundle identifier (marker, WebKit storage, caches, preferences)."""
        library = self.home / "Library"
        return [library / "Application Support" / APP_ID, library / "WebKit" / APP_ID, library / "Caches" / APP_ID,
                library / "Preferences" / f"{APP_ID}.plist"]


def layout(home: Optional[Path] = None) -> Layout:
    home = Path(home) if home is not None else Path.home()
    return Layout(home, paths.data_path(home), paths.claude_dir(home))


@dataclass
class Line:
    """One output line: ``label: status (detail)``, or ``label: detail status`` for a path (``detail_first``)."""

    label: str
    status: str
    detail: str = ""
    detail_first: bool = False

    @property
    def text(self) -> str:
        if not self.label:
            return self.detail
        if self.detail_first:
            return f"{self.label}: {self.detail} {self.status}"
        return f"{self.label}: {self.status} ({self.detail})" if self.detail else f"{self.label}: {self.status}"

    @property
    def err(self) -> bool:
        return self.status in ("warning", "failed")


@dataclass
class Result:
    lines: List[Line] = field(default_factory=list)

    @property
    def code(self) -> int:
        return 1 if any(line.status == "failed" for line in self.lines) else 0


def _info(text: str) -> Line:
    return Line("", "", text)


def _done(dry_run: bool, verb: str) -> str:
    return f"would {verb}" if dry_run else "ok"


def run_command(cmd: Sequence[str], timeout: float = 30.0) -> Tuple[int, str]:
    """Run a command and return (exit code, stdout); a missing program is 127, a timeout 124."""
    try:
        done = subprocess.run(list(cmd), capture_output=True, text=True, errors="replace", timeout=timeout,
                              check=False)
        return done.returncode, done.stdout
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""


def python_ok(path: str) -> bool:
    """Python 3.9 or newer with sqlite3."""
    code, _ = run_command([path, "-c", "import sys, sqlite3; sys.exit(sys.version_info < (3, 9))"], timeout=10.0)
    return code == 0


# ---------------------------------------------------------------- trust (a foreign account must not supply code)

def _unsafe(st: os.stat_result, uid: int, admin_gid: int, strict: bool) -> bool:
    if st.st_uid not in (uid, 0):
        return True
    if st.st_mode & stat.S_IWOTH:
        return True
    return bool(st.st_mode & stat.S_IWGRP) and (strict or st.st_gid != admin_gid)


def untrusted(path: Any, uid: int, admin_gid: int, strict: Sequence[Any] = ()) -> Optional[Path]:
    """The first place that makes ``path`` untrustworthy, or None.

    Checked on the resolved path and every parent up to ``/``: the owner is the user or root, nobody but the owner
    may write, and the group only if it is ``admin``. ``strict`` paths (the files themselves) must not be group
    writable at all.
    """
    real = Path(os.path.realpath(path))
    try:
        for place in (real, *real.parents):
            if _unsafe(os.stat(place), uid, admin_gid, strict=False):
                return place
        for place in strict:
            if _unsafe(os.stat(place), uid, admin_gid, strict=True):
                return Path(place)
    except OSError:
        return real
    return None


def stable_origin(path: Path) -> Path:
    """A Homebrew Cellar path (``<prefix>/Cellar/tokentempo/<version>/...``) as the ``<prefix>/opt/tokentempo/...`` path.

    ``opt/tokentempo`` is the link Homebrew moves on ``brew upgrade``; the Cellar folder disappears with the old
    version. Pure path work: ``brew`` is not run at run time. Any other path comes back unchanged.
    """
    parts = path.parts
    for i in range(1, len(parts) - 2):
        if parts[i] == "Cellar" and parts[i + 1] == "tokentempo":
            return Path(*parts[:i], "opt", "tokentempo", *parts[i + 3:])
    return path


def origin_kind(path: Path) -> str:
    """"homebrew" below ``<prefix>/opt/tokentempo`` of a prefix that has a ``Cellar`` folder, else "clone".

    A clone that happens to sit in a folder called ``opt`` must not count: its path is no stable link.
    """
    parts = path.parts
    for i in range(len(parts) - 1):
        if parts[i] == "opt" and parts[i + 1] == "tokentempo" and (Path(*parts[:i]) / "Cellar").is_dir():
            return "homebrew"
    return "clone"


def _entries(base: Path) -> List[Path]:
    """``base`` and everything below it (files and folders, without ``__pycache__``), as the copy takes it."""
    if not base.exists():
        return []
    found = [base]
    if base.is_dir():
        found += sorted(p for p in base.rglob("*") if not _skipped(p.relative_to(base)))
    return found


def _origin_files(origin: Path) -> List[Path]:
    """Everything ``setup`` copies out of the origin: the program files, the skills and a built app bundle."""
    entries = [e for top in COPY_PARTS for e in _entries(origin / top)]
    return entries + _entries(origin / Layout.bundle_name)


# ---------------------------------------------------------------- the copy

def _skipped(path: Path) -> bool:
    return "__pycache__" in path.parts or path.suffix == ".pyc"


def tree_hashes(root: Path, tops: Sequence[str]) -> Dict[str, str]:
    """SHA-256 of every file below the given top entries of ``root``, keyed by the relative path."""
    result: Dict[str, str] = {}
    for top in tops:
        base = root / top
        found = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for path in found:
            rel = path.relative_to(root)
            if path.is_file() and not _skipped(rel):
                result[rel.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def _copy_tree(origin: Path, target: Path, rels: Sequence[str]) -> None:
    for rel in rels:
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(origin / rel, destination)


def replace_tree(target: Path, populate: Callable[[Path], None]) -> None:
    """Build ``target`` anew beside it, then swap: ``target.new-<pid>``, ``target`` to ``.old-<pid>``, rename, drop."""
    fresh = target.with_name(f"{target.name}.new-{os.getpid()}")
    old = target.with_name(f"{target.name}.old-{os.getpid()}")
    fresh.mkdir(parents=True)
    populate(fresh)
    if target.exists():
        os.rename(target, old)
    os.rename(fresh, target)
    if old.exists():
        shutil.rmtree(old)


def has_leftovers(target: Path) -> bool:
    """True if an interrupted swap left ``.new-*`` or ``.old-*`` beside ``target``."""
    parent = target.parent
    return parent.is_dir() and any(True for pattern in (f"{target.name}.new-*", f"{target.name}.old-*")
                                   for _ in parent.glob(pattern))


def copy_matches(origin: Path, copy: Path) -> bool:
    """True if ``copy`` holds exactly the files of ``origin`` (SHA-256 per file, ``__pycache__`` ignored)."""
    return _hashes_of(copy) == tree_hashes(origin, COPY_PARTS)


def _hashes_of(root: Path) -> Optional[Dict[str, str]]:
    return tree_hashes(root, sorted(p.name for p in root.iterdir())) if root.is_dir() else None


def clean_interrupted(target: Path) -> Optional[str]:
    """Remove ``.new-*``/``.old-*`` leftovers of an interrupted swap; with no ``target`` and one ``.old-*``, restore it.

    Returns "restored", "removed" or None. Only called under ``setup.lock``.
    """
    if not target.parent.is_dir():
        return None
    olds = sorted(target.parent.glob(f"{target.name}.old-*"))
    leftovers = sorted(target.parent.glob(f"{target.name}.new-*")) + olds
    restored = False
    if not target.exists() and len(olds) == 1:
        os.rename(olds[0], target)
        leftovers.remove(olds[0])
        restored = True
    for path in leftovers:
        shutil.rmtree(path, ignore_errors=True)
    return "restored" if restored else "removed" if leftovers else None


# ---------------------------------------------------------------- install record and wrapper

def read_record(lay: Layout) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(lay.record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _wrote(record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    wrote = record.get("wrote") if record else None
    return dict(wrote) if isinstance(wrote, dict) else {}


def _without_time(record: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in record.items() if key != "installed_at"}


def write_record(lay: Layout, record: Dict[str, Any], on_disk: Optional[Dict[str, Any]], now: float,
                 dry_run: bool) -> str:
    """"unchanged" when nothing but ``installed_at`` differs; else write it (``installed_at`` = now) and say so."""
    if on_disk is not None and _without_time(on_disk) == _without_time(record):
        return "unchanged"
    if not dry_run:
        record["installed_at"] = int(now)
        write_json_atomic(lay.record, record)
    return _done(dry_run, "write")


def _quote(path: str) -> str:
    """A path inside double quotes in bash."""
    return '"' + re.sub(r'([\\"$`])', r"\\\1", path) + '"'


def wrapper_text(lay: Layout, pythons: Sequence[str], homebrew_origin: Optional[Path] = None) -> str:
    """The script behind ``bin/tokentempo``: the core, started by the first Python that is still there.

    With a Homebrew origin the ``opt`` path comes first (``brew upgrade`` takes effect at once) and the copy is the
    fallback after ``brew uninstall``; a single ``[ -f ]``, no process before the interpreter.
    """
    interpreters = " ".join(_quote(p) for p in pythons)
    copy = _quote(str(lay.app / "src" / "cli.py"))
    if homebrew_origin is None:
        core = [f"CORE={copy}"]
    else:
        core = [f"CORE={_quote(str(homebrew_origin / 'src' / 'cli.py'))}", f'[ -f "$CORE" ] || CORE={copy}']
    return "\n".join([
        "#!/bin/bash",
        "# written by tokentempo setup",
        *core,
        f"for PY in {interpreters}; do",
        '  [ -x "$PY" ] && exec "$PY" "$CORE" "$@"',
        "done",
        'echo "tokentempo: no Python 3.9+ found, run tokentempo setup" >&2; exit 127',
        ""])


def write_executable_atomic(path: Path, text: str) -> bool:
    """Write a script with mode 0755 through a temporary file; False if it already has exactly this content."""
    try:
        if path.read_text(encoding="utf-8") == text and os.access(path, os.X_OK):
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp, 0o755)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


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
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


# ---------------------------------------------------------------- own entries ("equivalent" to this install)

def _unquoted(text: str) -> str:
    """``text`` without quote characters: the shell quoting of a command and the path it quotes compare equal."""
    return text.replace('"', "").replace("'", "")


def _plain(command: str, lay: Layout) -> str:
    return _unquoted(doctor._expand_home(command, lay.home).replace("'\\''", "'"))


_MOVED_WRAPPER = re.compile(r"/tokentempo/bin/tokentempo(?=[\s;]|$)")


def own_level(command: str, lay: Layout, wrote: Optional[str]) -> Optional[int]:
    """How a statusline command relates to this install, or None if it is foreign.

    1: it calls the wrapper of this data folder; 2: it is exactly what setup wrote; 3: it calls a wrapper of
    another place that ends in ``/tokentempo/bin/tokentempo`` (home moved, earlier ``TOKENTEMPO_HOME``).
    """
    plain = _plain(command, lay)
    wrapper = _unquoted(str(lay.wrapper))
    if wrapper in plain and "statusline" in plain.replace(wrapper, ""):
        return 1
    if wrote and command == wrote:
        return 2
    if _MOVED_WRAPPER.search(plain) and "statusline" in _MOVED_WRAPPER.sub("", plain):
        return 3
    return None


def _statusline_command(settings: Dict[str, Any]) -> str:
    line = settings.get("statusLine")
    command = line.get("command") if isinstance(line, dict) else None
    return command if isinstance(command, str) else ""


def step_statusline(lay: Layout, dry_run: bool, takeover: bool, wrote: Dict[str, Any]) -> Tuple[Line, Optional[str]]:
    """Returns the output line and the command to remember in ``wrote`` (None: leave ``wrote`` alone)."""
    try:
        settings = load_json_file(lay.settings)
    except (OSError, ValueError):
        return Line("statusline", "failed", f"{lay.settings} is not a valid JSON object, left unchanged"), None
    command = f"{_squote(str(lay.wrapper))} statusline"
    existing = _statusline_command(settings)
    level = own_level(existing, lay, wrote.get("statusline")) if existing else None
    if level in (1, 2):
        return Line("statusline", "unchanged"), (existing if takeover and level == 1 else None)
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
            config = load_json_file(lay.config)
            config["chain_statusline_command"] = chained
            save_json_file(lay.config, config)
        original = json.loads(json.dumps(settings))
        settings["statusLine"] = {"type": "command", "command": command, "padding": 0}
        if settings != original:
            if lay.settings.exists():
                shutil.copy2(lay.settings, lay.settings.with_name(lay.settings.name + ".bak-tokentempo"))
            save_json_file(lay.settings, settings)
    except (OSError, ValueError) as exc:
        return Line("statusline", "failed", safe_text(exc)), None
    return Line("statusline", "ok", note), command


# ---------------------------------------------------------------- hook, MCP server, skill link

HOOK_TIMEOUT = 3
# The protection in front of the call: ``[ -x "$B" ] || exit 0``; the guard call must come after it.
_GUARD_CHECK = re.compile(r"\[ -x [^\]]*\] \|\| exit 0")
MCP_NOTE = ("note: the MCP server gives every connected agent the project paths and branch names of your projects "
            "with token sums (no message content); register with --scope project or local if you do not want that "
            "for every session")




def _squote(path: str) -> str:
    """A path inside single quotes in bash."""
    return "'" + path.replace("'", "'\\''") + "'"


def guard_command(lay: Layout) -> str:
    """The hook command of ``docs/installation.md``."""
    return f'B={_squote(str(lay.wrapper))}; [ -x "$B" ] || exit 0; "$B" guard || exit 0'


def hook_level(command: str, lay: Layout, wrote: Optional[str]) -> Optional[int]:
    """How a hook command relates to this install, or None if it is foreign (levels as in ``own_level``).

    The wrapper path may stand in an assignment (``B="$HOME/..."``), as in the hook of hq; ``guard`` must follow
    ``[ -x ... ] || exit 0``.
    """
    plain = _plain(command, lay)
    check = _GUARD_CHECK.search(plain)
    if check is None:
        return None
    wrapper = _unquoted(str(lay.wrapper))
    tail = _MOVED_WRAPPER.sub("", plain[check.end():].replace(wrapper, ""))
    if "guard" not in tail:
        return None
    if wrapper in plain:
        return 1
    if wrote and command == wrote:
        return 2
    return 3 if _MOVED_WRAPPER.search(plain) else None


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
    backup = lay.settings.with_name(lay.settings.name + ".bak-tokentempo")
    if lay.settings.exists() and not backup.exists():
        shutil.copy2(lay.settings, backup)


def step_guard(lay: Layout, dry_run: bool, wrote: Dict[str, Any]) -> Tuple[Line, Optional[str]]:
    """Returns the line and the command to remember in ``wrote`` (None: leave ``wrote`` alone)."""
    try:
        settings = load_json_file(lay.settings)
    except (OSError, ValueError):
        return Line("hook", "failed", f"{lay.settings} is not a valid JSON object, left unchanged"), None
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
        hooks = settings.setdefault("hooks", {})
        hooks.setdefault("PreToolUse", []).append(
            {"matcher": "Agent", "hooks": [{"type": "command", "timeout": HOOK_TIMEOUT, "command": command}]})
    try:
        _backup_settings(lay)
        save_json_file(lay.settings, settings)
    except OSError as exc:
        return Line("hook", "failed", safe_text(exc)), None
    return Line("hook", "ok"), command


def step_guard_teardown(lay: Layout, dry_run: bool, record: Optional[Dict[str, Any]]) -> Line:
    try:
        settings = load_json_file(lay.settings)
    except (OSError, ValueError):
        return Line("hook", "failed", f"{lay.settings} is not a valid JSON object, left unchanged")
    wrote = _wrote(record).get("hook")
    found = [(entry, hook, hook_level(hook["command"], lay, wrote)) for entry, hook in _agent_hooks(settings)]
    ours = [(entry, hook) for entry, hook, level in found if level in (1, 2)]
    if not ours:
        # Nothing equivalent is left; a foreign guard hook that replaced ours is still not ours to touch.
        changed = bool(wrote) and any(doctor._is_guard_command(hook["command"]) for _, hook, _ in found)
        return Line("hook", "kept", "not ours") if changed else Line("hook", "unchanged")
    if not wrote:
        return Line("hook", "kept", "not ours")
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


def _claude_json_candidates(lay: Layout) -> List[Path]:
    """Where ``claude mcp add --scope user`` keeps the servers: next to the config dir, else in the home."""
    home_file = lay.home / ".claude.json"
    return [lay.claude / ".claude.json", home_file] if lay.claude != lay.home / ".claude" else [home_file]


def _mcp_entry(lay: Layout) -> Any:
    """The user-scope entry ``tokentempo`` of ``mcpServers`` (anything else of the file is never looked at)."""
    for candidate in _claude_json_candidates(lay):
        data = read_json(candidate, default=None)
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if isinstance(servers, dict) and "tokentempo" in servers:
            return servers["tokentempo"]
    return None


def mcp_level(entry: Any, lay: Layout) -> Optional[int]:
    """1: the wrapper of this data folder, 3: another wrapper that ends in ``/tokentempo/bin/tokentempo``."""
    command = entry.get("command") if isinstance(entry, dict) else None
    if not isinstance(command, str) or entry.get("args") != ["mcp"]:
        return None
    plain = _plain(command, lay)
    if plain == str(lay.wrapper):
        return 1
    return 3 if plain.endswith("/tokentempo/bin/tokentempo") else None


def _mcp_add(lay: Layout) -> List[str]:
    return ["claude", "mcp", "add", "--scope", "user", "tokentempo", "--", str(lay.wrapper), "mcp"]


MCP_REMOVE = ["claude", "mcp", "remove", "--scope", "user", "tokentempo"]


def step_mcp(lay: Layout, dry_run: bool, runner: Runner) -> Tuple[List[Line], bool]:
    """Returns the lines and whether setup wrote the entry (for ``wrote``)."""
    entry = _mcp_entry(lay)
    level = mcp_level(entry, lay) if entry is not None else None
    if entry is not None and level is None:
        return [Line("mcp", "kept", "not ours")], False
    if level == 1:
        return [Line("mcp", "unchanged"), _info(MCP_NOTE)], False
    if runner(["claude", "--version"])[0] == 127:
        hint = " ".join(_mcp_add(lay))
        return [Line("mcp", "skipped", f"claude not found in PATH; run: {hint}")], False
    if dry_run:
        return [Line("mcp", "would replace" if level == 3 else "would write"), _info(MCP_NOTE)], False
    if level == 3 and runner(MCP_REMOVE)[0] != 0:
        return [Line("mcp", "failed", "claude mcp remove failed for the entry at the old place")], False
    code = runner(_mcp_add(lay))[0]
    if code != 0:
        return [Line("mcp", "failed", f"claude mcp add exited with {code}")], False
    return [Line("mcp", "ok"), _info(MCP_NOTE)], True


def step_mcp_teardown(lay: Layout, dry_run: bool, runner: Runner, record: Optional[Dict[str, Any]]) -> Line:
    entry = _mcp_entry(lay)
    if entry is None:
        return Line("mcp", "unchanged")
    if _wrote(record).get("mcp") is not True or mcp_level(entry, lay) != 1:
        return Line("mcp", "kept", "not ours")
    if dry_run:
        return Line("mcp", "would remove")
    code = runner(MCP_REMOVE)[0]
    if code == 127:
        return Line("mcp", "warning", f"claude not found in PATH; run: {' '.join(MCP_REMOVE)}")
    return Line("mcp", "ok") if code == 0 else Line("mcp", "failed", f"claude mcp remove exited with {code}")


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
    wrote = _wrote(record).get("skill_link")
    if not wrote or current != wrote:
        return Line("skill link", "kept", "not ours")
    if dry_run:
        return Line("skill link", "would remove")
    try:
        link.unlink()
    except OSError as exc:
        return Line("skill link", "failed", safe_text(exc))
    return Line("skill link", "ok")


# ---------------------------------------------------------------- the collector

def plist_bytes(lay: Layout) -> bytes:
    # Run it through the wrapper: macOS lists the background item under the file name of the program, and with
    # the interpreter there it showed up as "python3".
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [str(lay.wrapper), "collect"],
        "StartInterval": 900,
        "RunAtLoad": True,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": str(lay.data / "logs" / "collector.log"),
        "StandardErrorPath": str(lay.data / "logs" / "collector.log"),
    })


_JOB_PATH = re.compile(r"^\tpath = (.+?)\s*$", re.MULTILINE)
_JOB_PROGRAM = re.compile(r"^\tprogram = (.+?)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class Job:
    """What ``launchctl print`` says about the job under the collector's label (None: the line is not there)."""

    loaded: bool
    path: Optional[str] = None
    program: Optional[str] = None


def _job(runner: Runner, uid: int) -> Job:
    """Whether a job runs under the collector's label, the plist it came from and the program it starts."""
    code, out = runner(["launchctl", "print", f"gui/{uid}/{LABEL}"])
    if code != 0:
        return Job(False)
    path, program = _JOB_PATH.search(out or ""), _JOB_PROGRAM.search(out or "")
    return Job(True, path.group(1) if path else None, program.group(1) if program else None)


def _same_file(a: str, b: Any) -> bool:
    return os.path.realpath(a) == os.path.realpath(b)


def _foreign(lay: Layout, job: Job) -> bool:
    """True if the loaded job comes from another plist or starts another program than ours.

    The plist path hangs on ``HOME`` alone: a second installation with its own data folder under the same home
    has the same path and differs only in the program. A line missing from the output is not held against the job.
    """
    if not job.loaded:
        return False
    if job.path is not None and not _same_file(job.path, lay.plist):
        return True
    return job.program is not None and not _same_file(job.program, lay.wrapper)


def _where(lay: Layout, job: Job) -> str:
    """Where a foreign job comes from, with its program when that differs from ours."""
    place = job.path or str(lay.plist)
    if job.program is not None and not _same_file(job.program, lay.wrapper):
        return f"{place}, which starts {job.program}"
    return place


def _not_ours_lines(path: str, hint: str) -> List[Line]:
    return [Line("collector", "kept", "not ours"), _info(f"the collector loaded under this label comes from {path}; {hint}")]


def step_collector(lay: Layout, dry_run: bool, runner: Runner, uid: int, replace: bool = False) -> List[Line]:
    desired = plist_bytes(lay)
    try:
        current: Optional[bytes] = lay.plist.read_bytes()
    except OSError:
        current = None
    changed = current != desired
    job = _job(runner, uid)
    loaded = job.loaded
    foreign = _foreign(lay, job)
    keep = foreign and not replace
    where = _where(lay, job)
    if not changed and loaded and not foreign:
        return [Line("collector", "unchanged")]
    if dry_run:
        if keep:
            return _not_ours_lines(where, "use --replace-collector to take it over")
        return [Line("collector", "would replace" if foreign else "would write")]
    # The plist of the other installation may be the very file at our path: it keeps what it loaded from.
    if keep and job.path is not None and _same_file(job.path, lay.plist):
        return _not_ours_lines(where, "left loaded, run setup with --replace-collector to take it over")
    try:
        if changed:
            (lay.data / "logs").mkdir(parents=True, exist_ok=True)
            lay.plist.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(lay.plist.parent))
            with os.fdopen(fd, "wb") as handle:
                handle.write(desired)
            os.replace(tmp, lay.plist)
    except OSError as exc:
        return [Line("collector", "failed", safe_text(exc))]
    if keep:
        return _not_ours_lines(where, "left loaded, run setup with --replace-collector to take it over")
    if loaded:
        runner(["launchctl", "bootout", f"gui/{uid}/{LABEL}"])
    if runner(["launchctl", "bootstrap", f"gui/{uid}", str(lay.plist)])[0] != 0:
        return [Line("collector", "warning", "could not schedule the collector, run setup once from Terminal")]
    return [Line("collector", "ok")]


# ---------------------------------------------------------------- setup

def _resolve_origin(lay: Layout, origin: Optional[Path], running_core: Optional[Path],
                    record: Optional[Dict[str, Any]]) -> Optional[Path]:
    if origin is not None:
        return Path(origin).expanduser()
    if running_core is not None:
        core = Path(running_core).resolve()
        data = Path(os.path.realpath(lay.data))
        if core != data and data not in core.parents:
            return core
    recorded = record.get("origin_path") if record else None
    return Path(recorded) if isinstance(recorded, str) and recorded else None


def _step_one(lay: Layout, origin: Optional[Path], running_core: Optional[Path], uid: int, admin_gid: int,
              candidates: Sequence[str], probe: Callable[[str], bool],
              record: Optional[Dict[str, Any]]) -> Tuple[List[Line], Optional[Path], Path, List[str]]:
    """Python, origin and the trust check; writes nothing.

    Returns (lines, resolved origin, stable origin, usable Pythons). The stable origin is what the record keeps:
    the ``opt`` path for Homebrew, the resolved path for a clone.
    """
    chosen = _resolve_origin(lay, origin, running_core, record)
    if chosen is None:
        return [Line("origin", "failed", "give --origin")], None, Path(), []
    chosen = stable_origin(chosen)
    if not (chosen / "src" / "cli.py").is_file():
        return [Line("origin", "failed", f"not an origin: {chosen}")], None, chosen, []
    resolved = Path(os.path.realpath(chosen))
    if untrusted(resolved, uid, admin_gid, strict=[resolved, *_origin_files(resolved)]) is not None:
        return [Line("origin", "failed", f"origin not trusted: {chosen}")], None, chosen, []
    usable = [c for c in candidates if os.access(c, os.X_OK) and untrusted(c, uid, admin_gid) is None and probe(c)]
    if not usable:
        return [Line("python", "failed", "Python 3.9+ not found. Install the Xcode Command Line Tools "
                                         "(xcode-select --install) or Homebrew Python.")], None, chosen, []
    stable = chosen if origin_kind(chosen) == "homebrew" else resolved
    return [Line("python", "ok", usable[0], detail_first=True),
            Line("origin", "ok", str(resolved), detail_first=True)], resolved, stable, usable


def setup(lay: Layout, *, origin: Optional[Path] = None, running_core: Optional[Path] = None,
          no_statusline: bool = False, core_only: bool = False, dry_run: bool = False,
          guard: bool = False, mcp: bool = False, skill_link: bool = False, replace_collector: bool = False,
          runner: Runner = run_command, uid: Optional[int] = None, admin_gid: int = ADMIN_GID,
          candidates: Sequence[str] = PYTHON_CANDIDATES, probe: Callable[[str], bool] = python_ok,
          bootstrap: Callable[[], str], now: Optional[float] = None) -> Result:
    """Everything ``tokentempo setup`` does, one output line per step."""
    uid = os.getuid() if uid is None else uid
    now = time.time() if now is None else now
    record = read_record(lay)
    lines, resolved, stable, pythons = _step_one(lay, origin, running_core, uid, admin_gid, candidates, probe, record)
    if resolved is None:
        return Result(lines)
    switches = (guard, mcp, skill_link)
    before = record.get("origin") if record else None
    after = origin_kind(stable)
    if before in ("clone", "homebrew") and before != after:
        lines.insert(0, _info(f"origin changed: {before} \u2192 {after}"))
    if dry_run:
        return Result(lines + _locked_steps(lay, resolved, stable, pythons, no_statusline, core_only, True, runner,
                                            uid, bootstrap, now, switches, replace_collector))
    try:
        lay.data.mkdir(parents=True, exist_ok=True)
        with locking.exclusive(lay.lock) as got:
            if not got:
                return Result([Line("setup", "failed", "another setup is running")])
            return Result(lines + _locked_steps(lay, resolved, stable, pythons, no_statusline, core_only, False,
                                                runner, uid, bootstrap, now, switches, replace_collector))
    except OSError as exc:
        return Result([Line("setup", "failed", safe_text(exc))])


def _locked_steps(lay: Layout, origin: Path, stable: Path, pythons: List[str], no_statusline: bool, core_only: bool,
                  dry_run: bool, runner: Runner, uid: int, bootstrap: Callable[[], str], now: float,
                  switches: Tuple[bool, bool, bool] = (False, False, False),
                  replace_collector: bool = False) -> List[Line]:
    lines: List[Line] = []
    try:
        if not dry_run and clean_interrupted(lay.app) == "restored":
            lines.append(Line("copy", "warning", "restored the copy from an interrupted run"))
    except OSError as exc:
        return [Line("copy", "failed", safe_text(exc))]
    previous = read_record(lay)
    wrote = _wrote(previous)

    # the copy
    wanted = tree_hashes(origin, COPY_PARTS)
    if _hashes_of(lay.app) == wanted:
        lines.append(Line("copy", "unchanged", str(lay.app), detail_first=True))
    elif dry_run:
        lines.append(Line("copy", "would write", str(lay.app), detail_first=True))
    else:
        try:
            replace_tree(lay.app, lambda target: _copy_tree(origin, target, sorted(wanted)))
        except OSError as exc:
            lines.append(Line("copy", "failed", safe_text(exc)))
            return lines
        lines.append(Line("copy", "ok", str(lay.app), detail_first=True))

    # install record and wrapper
    kind = origin_kind(stable)
    homebrew = stable if kind == "homebrew" else None
    record = {"version": RECORD_VERSION, "origin": kind, "origin_path": str(stable), "python": pythons[0],
              "wrote": wrote}
    if previous is not None and previous.get("installed_at") is not None:
        record["installed_at"] = previous["installed_at"]
    try:
        script = wrapper_text(lay, pythons, homebrew)
        wrapper_new = write_executable_atomic(lay.wrapper, script) if not dry_run else \
            not (lay.wrapper.is_file() and lay.wrapper.read_text(encoding="utf-8") == script)
        status = write_record(lay, record, previous, now, dry_run)
    except OSError as exc:
        lines.append(Line("wrapper", "failed", safe_text(exc)))
        return lines
    lines.append(Line("wrapper", _done(dry_run, "write") if wrapper_new else "unchanged", str(lay.wrapper),
                      detail_first=True))
    lines.append(Line("record", status, str(lay.record), detail_first=True))
    if core_only:
        return lines
    on_disk = previous if status == "unchanged" else json.loads(json.dumps(record))

    # history, only while there is none
    if lay.history.exists():
        lines.append(Line("history", "unchanged", "already built"))
    elif dry_run:
        lines.append(Line("history", "would write"))
    else:
        try:
            outcome = bootstrap()
        except Exception as exc:  # noqa: BLE001 - one step must not stop the others
            lines.append(Line("history", "failed", safe_text(exc)))
        else:
            lines.append(Line("history", "ok" if lay.history.exists() else "skipped", safe_text(outcome)))

    # collector
    lines += step_collector(lay, dry_run, runner, uid, replace_collector)

    # statusline
    updates: Dict[str, Any] = {}
    persisted = {"updated": False, "failed": False, "on_disk": on_disk}

    def persist() -> None:
        """Write ``wrote`` after each step that added to it: an abort later on must not lose what stands in the
        settings, or neither ``teardown`` nor a later ``setup`` can tell it is ours."""
        if not updates or dry_run or persisted["failed"]:
            return
        record["wrote"] = {**wrote, **updates}
        try:
            if write_record(lay, record, persisted["on_disk"], now, False) != "unchanged":
                persisted["updated"] = True
        except OSError as exc:
            persisted["failed"] = True
            lines.append(Line("record", "failed", safe_text(exc)))
            return
        persisted["on_disk"] = json.loads(json.dumps(record))

    if no_statusline:
        lines.append(Line("statusline", "skipped", "--no-statusline"))
    else:
        line, remembered = step_statusline(lay, dry_run, takeover=previous is None, wrote=wrote)
        lines.append(line)
        if remembered is not None:
            updates["statusline"] = remembered
            persist()

    # hook, MCP server, skill link
    guard, mcp, skill_link = switches
    if guard:
        line, remembered = step_guard(lay, dry_run, wrote)
        lines.append(line)
        if remembered is not None:
            updates["hook"] = remembered
            persist()
    if mcp:
        mcp_lines, written = step_mcp(lay, dry_run, runner)
        lines += mcp_lines
        if written:
            updates["mcp"] = True
            persist()
    if skill_link:
        line, remembered = step_skill_link(lay, dry_run, wrote)
        lines.append(line)
        if remembered is not None:
            updates["skill_link"] = remembered
            persist()
    if persisted["updated"]:
        lines.append(Line("record", "ok", "wrote updated"))

    # the app
    lines += step_app(lay, origin, dry_run)

    if not dry_run and not any(line.status == "failed" for line in lines):
        lines.append(_info(""))
        lines.append(_info("Done. Use Claude Code once; the statusline shows your usage after the first answer."))
        lines.append(_info(f'Optional fallback via the undocumented usage endpoint: "{lay.wrapper}" '
                           "config api_fallback on"))
    return lines


# ---------------------------------------------------------------- the app and the fallback copy

def step_app(lay: Layout, origin: Path, dry_run: bool) -> List[Line]:
    """Copy a built app bundle from the origin to ``~/Applications``: same change check and swap as the copy.

    A bundle cannot be a link into ``opt``: the login item and Gatekeeper see the real path, which is gone after
    ``brew upgrade``. So the app stays a copy that ``setup`` renews.
    """
    lines: List[Line] = []
    try:
        if not dry_run and clean_interrupted(lay.bundle) == "restored":
            lines.append(Line("app", "warning", "restored the app from an interrupted run"))
    except OSError as exc:
        return [Line("app", "failed", safe_text(exc))]
    built = origin / lay.bundle.name
    if not built.is_dir():
        return lines + [Line("app", "skipped", "no app built")]
    try:
        if _hashes_of(built) == _hashes_of(lay.bundle):
            return lines + [Line("app", "unchanged", str(lay.bundle), detail_first=True)]
        if dry_run:
            return lines + [Line("app", "would write", str(lay.bundle), detail_first=True)]
        replace_tree(lay.bundle, lambda target: shutil.copytree(built, target, symlinks=True, dirs_exist_ok=True))
    except OSError as exc:
        return lines + [Line("app", "failed", safe_text(exc))]
    return lines + [Line("app", "ok", str(lay.bundle), detail_first=True)]


def sync_fallback_copy(lay: Layout, running_core: Path) -> str:
    """Bring the copy in the data folder level with a Homebrew origin; called by ``collect`` from that origin.

    After ``brew uninstall`` the copy takes over, and an old copy would read data that newer code wrote (there is
    no migration code). Returns "skipped" (not a Homebrew install, not run from the origin, origin gone), "busy"
    (``setup.lock`` is held), "unchanged" or "ok". Errors propagate; the collector logs them and goes on.
    """
    record = read_record(lay)
    recorded = record.get("origin_path") if record else None
    if not record or record.get("origin") != "homebrew" or not isinstance(recorded, str):
        return "skipped"
    origin = Path(os.path.realpath(recorded))
    core = Path(running_core).resolve()
    if core != origin and origin not in core.parents:
        return "skipped"
    if not (origin / "src" / "cli.py").is_file():
        return "skipped"
    wanted = tree_hashes(origin, COPY_PARTS)
    if _hashes_of(lay.app) == wanted and not has_leftovers(lay.app):
        return "unchanged"
    with locking.exclusive(lay.lock) as got:
        if not got:
            return "busy"
        clean_interrupted(lay.app)
        if _hashes_of(lay.app) != wanted:
            replace_tree(lay.app, lambda target: _copy_tree(origin, target, sorted(wanted)))
    return "ok"


# ---------------------------------------------------------------- teardown

def _login_item_lines(lay: Layout, dry_run: bool, runner: Runner, sleep: Callable[[float], None]) -> List[Line]:
    """Quit a running app, then let the app unregister its system login item (only the app itself can)."""
    lines: List[Line] = []
    pattern = f"{lay.bundle}/Contents/MacOS/"
    if runner(["pgrep", "-f", pattern])[0] == 0 and not dry_run:
        runner(["osascript", "-e", f'tell application id "{APP_ID}" to quit'])
        for _ in range(10):
            if runner(["pgrep", "-f", pattern])[0] != 0:
                break
            sleep(0.5)
        runner(["pkill", "-f", pattern])
        lines.append(Line("app process", "ok", "stopped"))
    executable = lay.bundle / "Contents" / "MacOS" / "tokentempo-app"
    if os.access(executable, os.X_OK):
        if dry_run:
            return lines + [Line("login item", "would remove")]
        code, _ = runner([str(executable), "--unregister-login-item"], timeout=UNREGISTER_SECONDS)
        # A build from before the switch existed opens the app normally and never returns; the time limit
        # ends it, and the hint covers it.
        return lines + [Line("login item", "ok") if code == 0 else Line("login item", "warning", UNREGISTER_HINT)]
    if (lay.home / "Library" / "Application Support" / APP_ID / "first-run-done").exists():
        # The app is gone but ran once, so it probably registered its login item, which stays in the system
        # settings with nobody left to remove it. Must be seen before a purge deletes the marker.
        return lines + [Line("login item", "warning", UNREGISTER_HINT)]
    return lines + [Line("login item", "unchanged")]


def step_statusline_teardown(lay: Layout, dry_run: bool, record: Optional[Dict[str, Any]]) -> Line:
    try:
        settings = load_json_file(lay.settings)
    except (OSError, ValueError):
        return Line("statusline", "failed", f"{lay.settings} is not a valid JSON object, left unchanged")
    existing = _statusline_command(settings)
    if not existing:
        return Line("statusline", "unchanged")
    wrote = _wrote(record).get("statusline")
    level = own_level(existing, lay, wrote)
    # With a record only what setup wrote counts; without one (before 0.2.0) install.sh wrote it.
    if level not in (1, 2) or (record is not None and not wrote):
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


def _collector_teardown(lay: Layout, dry_run: bool, runner: Runner, uid: int) -> List[Line]:
    job = _job(runner, uid)
    loaded = job.loaded
    if _foreign(lay, job):
        # Another installation's job: leave it loaded, take back only our own plist (the file the foreign job
        # loaded from, at our path, is the other installation's).
        lines = _not_ours_lines(_where(lay, job), "left loaded")
        if lay.plist.exists() and not (job.path is not None and _same_file(job.path, lay.plist)):
            if dry_run:
                lines.append(Line("collector plist", "would remove", str(lay.plist), detail_first=True))
            else:
                try:
                    lay.plist.unlink()
                    lines.append(Line("collector plist", "ok", str(lay.plist), detail_first=True))
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    lines.append(Line("collector plist", "failed", safe_text(exc)))
        return lines
    if not loaded and not lay.plist.exists():
        return [Line("collector", "unchanged")]
    if dry_run:
        return [Line("collector", "would remove")]
    warning = None
    if loaded and runner(["launchctl", "bootout", f"gui/{uid}/{LABEL}"])[0] != 0:
        warning = "could not unload the collector"
    try:
        lay.plist.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        return [Line("collector", "failed", safe_text(exc))]
    return [Line("collector", "warning", warning) if warning else Line("collector", "ok")]


def _remove(label: str, path: Path, dry_run: bool) -> Line:
    if not os.path.lexists(path):
        return Line(label, "unchanged", str(path), detail_first=True)
    if dry_run:
        return Line(label, "would remove", str(path), detail_first=True)
    try:
        shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    except OSError as exc:
        return Line(label, "failed", safe_text(exc))
    return Line(label, "ok", str(path), detail_first=True)


def _holds(data: Path, home: Path) -> bool:
    """True if ``data`` is the home, one of its parents or the root: a purge would delete far too much."""
    data, home = Path(os.path.realpath(data)), Path(os.path.realpath(home))
    return data == Path(data.anchor) or data == home or data in home.parents


def _recognizable(lay: Layout) -> bool:
    """True if the data folder shows what only tokentempo puts there: the install record or the history."""
    return any(path.is_file() for path in (lay.record, lay.database, lay.history))


def teardown(lay: Layout, *, purge: bool = False, dry_run: bool = False, runner: Runner = run_command,
             sleep: Callable[[float], None] = time.sleep, uid: Optional[int] = None) -> Result:
    """Everything ``tokentempo teardown`` does: the other processes first, the own code last."""
    uid = os.getuid() if uid is None else uid
    # Before the lock: taking it would already put a file into a folder that is not ours.
    if purge and lay.data.exists() and not _recognizable(lay):
        return Result([Line("data", "failed", f"refusing to remove {lay.data}: not a tokentempo data folder "
                                              f"(no {lay.record.name} or history in it), nothing was removed")])
    if dry_run or not lay.data.is_dir():
        return Result(_teardown_steps(lay, purge, dry_run, runner, sleep, uid))
    try:
        with locking.exclusive(lay.lock) as got:
            if not got:
                return Result([Line("teardown", "failed", "another setup is running")])
            return Result(_teardown_steps(lay, purge, dry_run, runner, sleep, uid))
    except OSError as exc:
        return Result([Line("teardown", "failed", safe_text(exc))])


def _teardown_steps(lay: Layout, purge: bool, dry_run: bool, runner: Runner, sleep: Callable[[float], None],
                    uid: int) -> List[Line]:
    if purge and _holds(lay.data, lay.home):
        return [Line("data", "failed", f"refusing to remove {lay.data}: it contains the home folder")]
    record = read_record(lay)
    lines = _login_item_lines(lay, dry_run, runner, sleep)
    lines.append(step_statusline_teardown(lay, dry_run, record))
    lines.append(step_guard_teardown(lay, dry_run, record))
    lines.append(step_mcp_teardown(lay, dry_run, runner, record))
    lines.append(step_skill_link_teardown(lay, dry_run, record))
    lines += _collector_teardown(lay, dry_run, runner, uid)
    # The record is the only memory of what setup wrote; with it gone, nobody finds an entry that is still there.
    failed = [line.label for line in lines if line.status == "failed"
              and line.label in ("statusline", "hook", "mcp", "skill link")]
    if failed:
        lines.append(Line("teardown", "kept", f"{', '.join(failed)} failed, kept the program and the install "
                                              "record, run teardown again once it is fixed"))
        return lines
    # Last the own code: the copy this process may be running from, then the wrapper and the record.
    lines.append(_remove("copy", lay.app, dry_run))
    lines.append(_remove("wrapper", lay.wrapper.parent, dry_run))
    lines.append(_remove("install record", lay.record, dry_run))
    if purge:
        lines.append(_remove("app", lay.bundle, dry_run))
        lines += [_remove("app data", folder, dry_run) for folder in lay.app_folders]
        lines.append(_remove("data", lay.data, dry_run))
    else:
        lines.append(Line("app", "skipped", f"kept {lay.bundle}, --purge removes it"))
        lines.append(Line("data", "skipped", f"kept {lay.data}, --purge removes it"))
    return lines
