"""What ``setup`` owns and how to recognize it: the places, the copy's hashes, the install record, the quoting of
paths in commands and the three levels at which an entry of a foreign file is "ours".

A leaf module: ``installer`` and ``claude_config`` (which write all this) and ``doctor`` (which only reads it) build on it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import paths
from .jsonio import read_json

LABEL = "io.github.muellerei.tokentempo.collector"
APP_ID = "io.github.muellerei.tokentempo"
# What a copy and an origin consist of (relative to the origin or to ``app/``).
COPY_PARTS = ("src/cli.py", "src/tokentempo", "skills")


# ---------------------------------------------------------------- places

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
    def costs_cache(self) -> Path:
        return self.data / "costs-cache.json"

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


def setup_layout(home: Optional[Path] = None) -> Layout:
    """The places ``setup`` writes into: here the variable goes first, or the noted folder could never change."""
    lay = layout(home)
    return replace(lay, claude=paths.env_claude_dir() or lay.claude)


# ---------------------------------------------------------------- the copy and the record

def skipped(path: Path) -> bool:
    return "__pycache__" in path.parts or path.suffix == ".pyc"


def tree_hashes(root: Path, tops: Sequence[str]) -> Dict[str, str]:
    """SHA-256 of every file below the given top entries of ``root``, keyed by the relative path."""
    result: Dict[str, str] = {}
    for top in tops:
        base = root / top
        found = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for path in found:
            rel = path.relative_to(root)
            if path.is_file() and not skipped(rel):
                result[rel.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def hashes_of(root: Path) -> Optional[Dict[str, str]]:
    return tree_hashes(root, sorted(p.name for p in root.iterdir())) if root.is_dir() else None


def copy_matches(origin: Path, copy: Path) -> bool:
    """True if ``copy`` holds exactly the files of ``origin`` (SHA-256 per file, ``__pycache__`` ignored)."""
    return hashes_of(copy) == tree_hashes(origin, COPY_PARTS)


def read_record(lay: Layout) -> Optional[Dict[str, Any]]:
    data = read_json(lay.record, default=None)
    return data if isinstance(data, dict) else None


def wrote_of(record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    wrote = record.get("wrote") if record else None
    return dict(wrote) if isinstance(wrote, dict) else {}


# ---------------------------------------------------------------- quoting

def quote(path: str) -> str:
    """A path inside double quotes in bash."""
    return '"' + re.sub(r'([\\"$`])', r"\\\1", path) + '"'


def squote(path: str) -> str:
    """A path inside single quotes in bash."""
    return "'" + path.replace("'", "'\\''") + "'"


def unquoted(text: str) -> str:
    """``text`` without quote characters: the shell quoting of a command and the path it quotes compare equal."""
    return text.replace('"', "").replace("'", "")


def expand_home(command: str, home: Path) -> str:
    """The command with ``$HOME``, ``${HOME}`` and a leading ``~/`` (also after a quote or ``=``) replaced by the home."""
    for variable in ("${HOME}", "$HOME"):
        command = command.replace(variable, str(home))
    return re.sub(r"(^|[\s'\"=])~/", lambda m: m.group(1) + str(home) + "/", command)


def plain_command(command: str, home: Path) -> str:
    """The command as it compares against a path: home expanded, ``setup``'s ``'it'\\''s'`` quoting undone, no quotes."""
    return unquoted(expand_home(command, home).replace("'\\''", "'"))


# ---------------------------------------------------------------- own entries ("equivalent" to this install)

_MOVED_WRAPPER = re.compile(r"/tokentempo/bin/tokentempo(?=[\s;]|$)")
# The protection in front of the call: ``[ -x "$B" ] || exit 0``; the guard call must come after it.
_GUARD_CHECK = re.compile(r"\[ -x [^\]]*\] \|\| exit 0")


def is_guard_command(command: str) -> bool:
    return "tokentempo" in command and "guard" in command.replace("tokentempo", "")


def own_level(command: str, lay: Layout, wrote: Optional[str]) -> Optional[int]:
    """How a statusline command relates to this install, or None if it is foreign.

    1: it calls the wrapper of this data folder; 2: it is exactly what setup wrote; 3: it calls a wrapper of
    another place that ends in ``/tokentempo/bin/tokentempo`` (home moved, earlier ``TOKENTEMPO_HOME``).
    """
    plain = plain_command(command, lay.home)
    wrapper = unquoted(str(lay.wrapper))
    if wrapper in plain and "statusline" in plain.replace(wrapper, ""):
        return 1
    if wrote and command == wrote:
        return 2
    if _MOVED_WRAPPER.search(plain) and "statusline" in _MOVED_WRAPPER.sub("", plain):
        return 3
    return None


def hook_level(command: str, lay: Layout, wrote: Optional[str]) -> Optional[int]:
    """How a hook command relates to this install, or None if it is foreign (levels as in ``own_level``).

    The wrapper path may stand in an assignment (``B="$HOME/..."``), as in a hook written by hand; ``guard`` must follow
    ``[ -x ... ] || exit 0``.
    """
    plain = plain_command(command, lay.home)
    check = _GUARD_CHECK.search(plain)
    if check is None:
        return None
    wrapper = unquoted(str(lay.wrapper))
    tail = _MOVED_WRAPPER.sub("", plain[check.end():].replace(wrapper, ""))
    if "guard" not in tail:
        return None
    if wrapper in plain:
        return 1
    if wrote and command == wrote:
        return 2
    return 3 if _MOVED_WRAPPER.search(plain) else None


def mcp_level(entry: Any, lay: Layout) -> Optional[int]:
    """1: the wrapper of this data folder, 3: another wrapper that ends in ``/tokentempo/bin/tokentempo``."""
    command = entry.get("command") if isinstance(entry, dict) else None
    if not isinstance(command, str) or entry.get("args") != ["mcp"]:
        return None
    plain = plain_command(command, lay.home)
    if plain == str(lay.wrapper):
        return 1
    return 3 if plain.endswith("/tokentempo/bin/tokentempo") else None
