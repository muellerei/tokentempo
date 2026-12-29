"""Setup and teardown of tokentempo for the logged-in user (``tokentempo setup`` / ``tokentempo teardown``).

One function per step. Everything the steps touch comes in as a parameter: the places (``Layout``), the runner for
``launchctl``, ``pgrep`` and the app, the owner and the admin group for the trust check and the Python candidates.
Nothing here creates the data folder on its own: ``paths.data_dir()`` does, so the planning
code uses ``paths.data_path()`` and a ``--dry-run`` leaves no trace.
"""

from __future__ import annotations

import contextlib
import copy
import os
import plistlib
import re
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence

from . import locking, paths
from .claude_config import (legacy_statusline, step_guard, step_guard_teardown, step_mcp, step_mcp_teardown, step_skill_link,
                            step_skill_link_teardown, step_statusline, step_statusline_teardown)
from .jsonio import safe_text, write_atomic, write_json_atomic
from .ownership import (APP_ID, COPY_PARTS, LABEL, Layout, hashes_of, layout,  # noqa: F401
                        quote, read_record, setup_layout, skipped, tree_hashes, wrote_of)
from .steps import Line, Result, Runner, info, run_command

ADMIN_GID = 80  # macOS group "admin": Homebrew's own folders are group writable for it
RECORD_VERSION = 1
PYTHON_CANDIDATES = ("/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3")
UNREGISTER_HINT = ("could not unregister the login item; remove TokenTempo under System Settings > General > "
                   "Login Items")
UNREGISTER_SECONDS = 5.0


def _done(dry_run: bool, verb: str) -> str:
    return f"would {verb}" if dry_run else "ok"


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

    Checked on the resolved path and every parent up to ``/``, and on the literal path (the link itself and the
    folders it sits in, not followed): the wrapper keeps a link as written, so whoever may write its folder could
    repoint it. The owner is the user or root, nobody but the owner may write, and the group only if it is
    ``admin``. ``strict`` paths (the files themselves) must not be group writable at all.
    """
    real = Path(os.path.realpath(path))
    literal = Path(os.path.abspath(path))
    try:
        for place in (real, *real.parents):
            if _unsafe(os.stat(place), uid, admin_gid, strict=False):
                return place
        if literal != real:
            for place in (literal, *literal.parents):
                if _unsafe(os.lstat(place), uid, admin_gid, strict=False):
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
        found += sorted(p for p in base.rglob("*") if not skipped(p.relative_to(base)))
    return found


def _origin_files(origin: Path) -> List[Path]:
    """Everything ``setup`` copies out of the origin: the program files, the skills and a built app bundle."""
    entries = [e for top in COPY_PARTS for e in _entries(origin / top)]
    return entries + _entries(origin / Layout.bundle_name)


# ---------------------------------------------------------------- the copy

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


def wrapper_text(lay: Layout, pythons: Sequence[str], homebrew_origin: Optional[Path] = None) -> str:
    """The script behind ``bin/tokentempo``: the core, started by the first Python that is still there.

    With a Homebrew origin the ``opt`` path comes first (``brew upgrade`` takes effect at once) and the copy is the
    fallback after ``brew uninstall``; a single ``[ -f ]``, no process before the interpreter.
    """
    interpreters = " ".join(quote(p) for p in pythons)
    fallback = quote(str(lay.app / "src" / "cli.py"))
    if homebrew_origin is None:
        core = [f"CORE={fallback}"]
    else:
        core = [f"CORE={quote(str(homebrew_origin / 'src' / 'cli.py'))}", f'[ -f "$CORE" ] || CORE={fallback}']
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
    write_atomic(path, text, mode=0o755)
    return True


# ---------------------------------------------------------------- the collector

def plist_bytes(lay: Layout) -> bytes:
    # Run it through the wrapper: macOS lists the background item under the file name of the program, and with
    # the interpreter there it showed up as "python3".
    job: Dict[str, Any] = {
        "Label": LABEL,
        "ProgramArguments": [str(lay.wrapper), "collect"],
        "StartInterval": 900,
        "RunAtLoad": True,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": str(lay.data / "logs" / "collector.log"),
        "StandardErrorPath": str(lay.data / "logs" / "collector.log"),
    }
    return plistlib.dumps(job)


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
    return [Line("collector", "kept", "not ours"), info(f"the collector loaded under this label comes from {path}; {hint}")]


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
            write_atomic(lay.plist, desired)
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

def _history_line(lay: Layout, collector: str) -> Line:
    """Setup reads no logs itself: the first run can take minutes, and launchd starts it when the job is loaded."""
    if lay.history.exists():
        return Line("history", "unchanged", "already built")
    if collector in ("ok", "unchanged", "would write", "would replace"):
        return Line("history", "skipped", "the first run of the collector builds it in the background")
    return Line("history", "skipped", "run `tokentempo bootstrap` to build it")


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


class _Resolved(NamedTuple):
    """What ``_step_one`` found: the lines, and (only when it got through) the origin and the Pythons."""

    lines: List[Line]
    origin: Optional[Path] = None
    stable: Optional[Path] = None
    pythons: Sequence[str] = ()


def _step_one(lay: Layout, origin: Optional[Path], running_core: Optional[Path], uid: int, admin_gid: int,
              candidates: Sequence[str], probe: Callable[[str], bool], record: Optional[Dict[str, Any]]) -> _Resolved:
    """Python, origin and the trust check; writes nothing.

    ``origin`` stays None when a check failed. ``stable`` is what the record keeps: the ``opt`` path for Homebrew,
    the resolved path for a clone.
    """
    chosen = _resolve_origin(lay, origin, running_core, record)
    if chosen is None:
        return _Resolved([Line("origin", "failed", "give --origin")])
    chosen = stable_origin(chosen)
    if not (chosen / "src" / "cli.py").is_file():
        return _Resolved([Line("origin", "failed", f"not an origin: {chosen}")])
    resolved = Path(os.path.realpath(chosen))
    if untrusted(resolved, uid, admin_gid, strict=[resolved, *_origin_files(resolved)]) is not None:
        return _Resolved([Line("origin", "failed", f"origin not trusted: {chosen}")])
    usable = [c for c in candidates if os.access(c, os.X_OK) and untrusted(c, uid, admin_gid) is None and probe(c)]
    if not usable:
        return _Resolved([Line("python", "failed", "Python 3.9+ not found. Install the Xcode Command Line Tools "
                                                   "(xcode-select --install) or Homebrew Python.")])
    stable = chosen if origin_kind(chosen) == "homebrew" else resolved
    return _Resolved([Line("python", "ok", usable[0], detail_first=True),
                      Line("origin", "ok", str(resolved), detail_first=True)], resolved, stable, usable)


@dataclass(frozen=True)
class Options:
    """The switches of ``setup`` that pass through to the steps."""

    no_statusline: bool = False
    core_only: bool = False
    dry_run: bool = False
    guard: bool = False
    mcp: bool = False
    skill_link: bool = False
    replace_collector: bool = False


def setup(lay: Layout, *, options: Options = Options(), origin: Optional[Path] = None,
          running_core: Optional[Path] = None, runner: Runner = run_command, uid: Optional[int] = None,
          admin_gid: int = ADMIN_GID, candidates: Sequence[str] = PYTHON_CANDIDATES,
          probe: Callable[[str], bool] = python_ok,
          now: Optional[float] = None) -> Result:
    """Everything ``tokentempo setup`` does, one output line per step."""
    uid = os.getuid() if uid is None else uid
    now = time.time() if now is None else now
    record = read_record(lay)
    found = _step_one(lay, origin, running_core, uid, admin_gid, candidates, probe, record)
    if found.origin is None or found.stable is None:
        return Result(found.lines)
    lines = found.lines
    before = record.get("origin") if record else None
    after = origin_kind(found.stable)
    if before in ("clone", "homebrew") and before != after:
        lines.insert(0, info(f"origin changed: {before} \u2192 {after}"))
    try:
        if not options.dry_run:
            lay.data.mkdir(parents=True, exist_ok=True)
        # A dry run takes no lock: it writes nothing.
        lock = contextlib.nullcontext(True) if options.dry_run else locking.exclusive(lay.lock, require_current=True)
        with lock as got:
            if not got:
                return Result([Line("setup", "failed", "another setup is running")])
            return Result(lines + _locked_steps(lay, found.origin, found.stable, found.pythons, options, runner, uid,
                                                now))
    except OSError as exc:
        if options.dry_run:
            raise
        return Result([Line("setup", "failed", safe_text(exc))])


class _RecordWriter:
    """Keeps ``wrote`` in the install record up to date, one step at a time.

    Written after each step that added to it: an abort later on must not lose what stands in the settings, or
    neither ``teardown`` nor a later ``setup`` can tell it is ours.
    """

    def __init__(self, lay: Layout, record: Dict[str, Any], wrote: Dict[str, Any], on_disk: Optional[Dict[str, Any]],
                 now: float, dry_run: bool, lines: List[Line]) -> None:
        self.lay, self.record, self.wrote, self.on_disk = lay, record, wrote, on_disk
        self.now, self.dry_run, self.lines = now, dry_run, lines
        self.updates: Dict[str, Any] = {}
        self.updated = False
        self.failed = False

    def step(self, key: str, lines: Sequence[Line], remembered: Any) -> None:
        """Add the lines of a step; ``remembered`` (None: nothing) goes under ``key`` into ``wrote``."""
        self.lines.extend(lines)
        if remembered is not None:
            self.updates[key] = remembered
            self.persist()

    def persist(self) -> None:
        if self.dry_run or self.failed:
            return
        self.record["wrote"] = {**self.wrote, **self.updates}
        try:
            if write_record(self.lay, self.record, self.on_disk, self.now, False) != "unchanged":
                self.updated = True
        except OSError as exc:
            self.failed = True
            self.lines.append(Line("record", "failed", safe_text(exc)))
            return
        self.on_disk = copy.deepcopy(self.record)


def _locked_steps(lay: Layout, origin: Path, stable: Path, pythons: Sequence[str], options: Options, runner: Runner,
                  uid: int, now: float) -> List[Line]:
    dry_run = options.dry_run
    lines: List[Line] = []
    try:
        if not dry_run and clean_interrupted(lay.app) == "restored":
            lines.append(Line("copy", "warning", "restored the copy from an interrupted run"))
    except OSError as exc:
        return [Line("copy", "failed", safe_text(exc))]
    previous = read_record(lay)
    wrote = wrote_of(previous)

    # the copy
    wanted = tree_hashes(origin, COPY_PARTS)
    if hashes_of(lay.app) == wanted:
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
    # Read from the file, not through ``paths``: the record belongs to this data folder.
    noted = previous.get(paths.CLAUDE_DIR_KEY) if previous else None
    env = paths.env_claude_dir()
    folder = str(env) if env else noted
    if folder is not None:
        record[paths.CLAUDE_DIR_KEY] = folder
    if previous is not None and previous.get("installed_at") is not None:
        record["installed_at"] = previous["installed_at"]
    # The record is written before the statusline step, and a core-only run (the app build) or an interrupted first
    # run stops in between: until a full run has handled the statusline, one from before still counts as ours.
    first_record = previous is None or previous.get("statusline_pending") is True
    if first_record:
        record["statusline_pending"] = True
        record["legacy_statusline"] = legacy_statusline(lay) if previous is None else previous.get("legacy_statusline")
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
    if folder != noted and not dry_run:
        # It keeps the week before for good, so it would go on showing the sums of the old folder.
        try:
            lay.costs_cache.unlink(missing_ok=True)
        except OSError as exc:
            lines.append(Line("cost cache", "warning", safe_text(exc)))
    if options.core_only:
        return lines
    on_disk = previous if status == "unchanged" else copy.deepcopy(record)

    collector = step_collector(lay, dry_run, runner, uid, options.replace_collector)
    lines += collector
    lines.append(_history_line(lay, collector[0].status))

    # statusline, hook, MCP server, skill link
    writer = _RecordWriter(lay, record, wrote, on_disk, now, dry_run, lines)
    legacy = record.get("legacy_statusline")
    if options.no_statusline:
        line = Line("statusline", "skipped", "--no-statusline")
        remembered = None
        statusline_checked = not first_record or legacy == ""
        if legacy:
            # Recognize the legacy entry without changing Claude's settings.
            checked, remembered = step_statusline(lay, True, takeover=legacy, wrote=wrote)
            statusline_checked = checked.status != "failed"
    else:
        # A full retry can recover a legacy command after unreadable settings are repaired.
        takeover = legacy if legacy is not None else first_record
        line, remembered = step_statusline(lay, dry_run, takeover=takeover, wrote=wrote)
        statusline_checked = line.status != "failed"
    writer.step("statusline", [line], remembered)
    if first_record and statusline_checked:
        record.pop("statusline_pending")
        record.pop("legacy_statusline")
        writer.persist()
    if options.guard:
        line, remembered = step_guard(lay, dry_run, wrote)
        writer.step("hook", [line], remembered)
    if options.mcp:
        mcp_lines, written = step_mcp(lay, dry_run, runner)
        writer.step("mcp", mcp_lines, True if written else None)
    if options.skill_link:
        line, remembered = step_skill_link(lay, dry_run, wrote)
        writer.step("skill_link", [line], remembered)
    if writer.updated:
        lines.append(Line("record", "ok", "wrote updated"))

    # the app
    lines += step_app(lay, origin, dry_run)

    if not dry_run and not any(line.status == "failed" for line in lines):
        lines.append(info(""))
        lines.append(info("Done. Use Claude Code once; the statusline shows your usage after the first answer."))
        lines.append(info(f'Optional fallback via the undocumented usage endpoint: "{lay.wrapper}" '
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
        if hashes_of(built) == hashes_of(lay.bundle):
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
    if not record or record.get("origin") != "homebrew":
        return "skipped"
    with locking.exclusive(lay.lock, require_current=True) as got:
        if not got:
            return "busy"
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
        if hashes_of(lay.app) == wanted and not has_leftovers(lay.app):
            return "unchanged"
        clean_interrupted(lay.app)
        if hashes_of(lay.app) != wanted:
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
    if loaded and runner(["launchctl", "bootout", f"gui/{uid}/{LABEL}"])[0] != 0:
        return [Line("collector", "failed", "could not unload the collector")]
    try:
        lay.plist.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        return [Line("collector", "failed", safe_text(exc))]
    return [Line("collector", "ok")]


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


def _leftovers(label: str, target: Path, dry_run: bool) -> List[Line]:
    """Remove ``.new-*``/``.old-*`` that an interrupted swap left beside ``target`` (``setup`` heals them, this is
    the way out for someone who does not run ``setup`` again). One line per leftover, none if there is nothing."""
    if not target.parent.is_dir():
        return []
    found = sorted(target.parent.glob(f"{target.name}.new-*")) + sorted(target.parent.glob(f"{target.name}.old-*"))
    return [_remove(label, path, dry_run) for path in found]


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
        with locking.exclusive(lay.lock, require_current=True) as got:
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
              and line.label in ("statusline", "hook", "mcp", "skill link", "collector", "collector plist")]
    if failed:
        lines.append(Line("teardown", "kept", f"{', '.join(failed)} failed, kept the program and the install "
                                              "record, run teardown again once it is fixed"))
        return lines
    # Last the own code: the copy this process may be running from, then the wrapper and the record.
    lines.append(_remove("copy", lay.app, dry_run))
    lines += _leftovers("copy leftover", lay.app, dry_run)
    lines.append(_remove("wrapper", lay.wrapper.parent, dry_run))
    lines.append(_remove("install record", lay.record, dry_run))
    if purge:
        lines.append(_remove("app", lay.bundle, dry_run))
        lines += _leftovers("app leftover", lay.bundle, dry_run)
        lines += [_remove("app data", folder, dry_run) for folder in lay.app_folders]
        lines.append(_remove("data", lay.data, dry_run))
    else:
        lines.append(Line("app", "skipped", f"kept {lay.bundle}, --purge removes it"
                          if os.path.lexists(lay.bundle) else "no app installed"))
        lines.append(Line("data", "skipped", f"kept {lay.data}, --purge removes it"
                          if os.path.lexists(lay.data) else "no data folder"))
    return lines
