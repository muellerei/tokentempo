"""Fallback source: ask Claude Code itself with its local `/usage` command.

`claude -p "/usage"` is answered by Claude Code locally (no model turn), so it is
expected to cost nothing. This module still checks the JSON result for turns or
cost and refuses to run again if either is ever non-zero.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple

from . import paths
from .model import FIVE_HOUR, SEVEN_DAY, Snapshot, Window

SOURCE_PROBE = "usage-probe"
PROBE_TIMEOUT_SECONDS = 45

# Lines look like "Current week (all models): 48% used · resets Oct 12 at 7:10pm (Europe/Berlin)".
_LINE = re.compile(r"^\s*Current (session|week \(all models\))\s*:\s*(\d+(?:\.\d+)?)\s*%\s*used(?P<rest>.*)$",
                   re.IGNORECASE)
_RESETS = re.compile(r"resets?\s+(?P<when>.+?)\s*(?:\((?P<tz>[A-Za-z_]+(?:/[A-Za-z_+\-]+)*)\))?\s*$", re.IGNORECASE)
_DATE_TIME = re.compile(
    r"^(?:(?P<mon>[A-Za-z]{3,9})\s+(?P<day>\d{1,2})(?:,)?\s*(?:at\s+)?)?"
    r"(?P<hour>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<ampm>am|pm)?$",
    re.IGNORECASE,
)
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


class ProbeError(Exception):
    """The probe could not run or its output was not understood."""


class ProbeCostError(ProbeError):
    """The probe reported model turns or cost: never run it again automatically."""


def find_claude() -> Optional[str]:
    """Locate the Claude Code CLI; launchd starts us with a minimal PATH."""
    home = Path.home()
    candidates = [
        home / ".claude" / "local" / "claude",
        home / ".local" / "bin" / "claude",
        Path("/opt/homebrew/bin/claude"),
        Path("/usr/local/bin/claude"),
        home / ".npm-global" / "bin" / "claude",
        home / ".bun" / "bin" / "claude",
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which("claude")


def _clean_env() -> Dict[str, str]:
    """Only what the CLI needs, so no session or project settings leak into the probe."""
    env = {key: os.environ[key] for key in ("HOME", "USER", "TMPDIR") if key in os.environ}
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    env["LANG"] = "en_US.UTF-8"
    env["NO_COLOR"] = "1"
    return env


def run_probe(claude: str) -> str:
    """Run `/usage` in an empty working directory and return its text result."""
    workdir = paths.data_dir() / "probe"
    workdir.mkdir(parents=True, exist_ok=True)
    base = [claude, "-p", "/usage", "--output-format", "json", "--no-session-persistence"]
    # --safe-mode skips hooks, MCP servers and plugins; older CLIs may not know it.
    for command in (base + ["--safe-mode"], base):
        try:
            completed = subprocess.run(command, cwd=str(workdir), env=_clean_env(), capture_output=True,
                                       text=True, timeout=PROBE_TIMEOUT_SECONDS, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProbeError(f"could not run claude: {exc}") from exc
        if completed.returncode == 0 or "unknown option" not in completed.stderr.lower():
            break
    if completed.returncode != 0:
        raise ProbeError(f"claude exited with {completed.returncode}: {completed.stderr.strip()[:200]}")
    try:
        payload = json.loads(completed.stdout)
    except ValueError as exc:
        raise ProbeError("claude did not return JSON") from exc
    if not isinstance(payload, dict):
        raise ProbeError("unexpected JSON from claude")
    turns = payload.get("num_turns") or 0
    cost = payload.get("total_cost_usd") or 0
    if turns or cost:
        raise ProbeCostError(f"/usage reported {turns} turns and ${cost}")
    result = payload.get("result")
    if not isinstance(result, str):
        raise ProbeError("no result text from claude")
    return result


def _zone(name: Optional[str]):
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo  # Python 3.9+
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - unknown zone: fall back to local time
        return None


def parse_reset(text: str, now: float) -> Optional[int]:
    """Turn "Oct 12 at 7:10pm (Europe/Berlin)" or "7pm (Europe/Berlin)" into epoch seconds."""
    match = _RESETS.search(text)
    if not match:
        return None
    when = match.group("when").strip().rstrip(".")
    parts = _DATE_TIME.match(when)
    if not parts:
        return None
    zone = _zone(match.group("tz"))
    reference = datetime.fromtimestamp(now, zone) if zone else datetime.fromtimestamp(now).astimezone()
    hour = int(parts.group("hour"))
    minute = int(parts.group("min") or 0)
    ampm = (parts.group("ampm") or "").lower()
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    if parts.group("mon"):
        month = _MONTHS.get(parts.group("mon")[:3].lower())
        if not month:
            return None
        try:
            moment = reference.replace(month=month, day=int(parts.group("day")), hour=hour, minute=minute,
                                       second=0, microsecond=0)
        except ValueError:
            return None
        if moment < reference - timedelta(days=2):  # e.g. "Jan 2" seen on Dec 30
            moment = moment.replace(year=moment.year + 1)
    else:
        moment = reference.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if moment <= reference:
            moment += timedelta(days=1)
    return int(moment.timestamp())


_HEADER = re.compile(r"^\s*Current (session|week \(all models\))\s*:?\s*$", re.IGNORECASE)
_USED = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*used(?P<rest>.*)$", re.IGNORECASE)


def _window_name(label: str) -> str:
    return FIVE_HOUR if label.lower() == "session" else SEVEN_DAY


def parse_usage_text(text: str, now: float, previous: Optional[Snapshot] = None) -> Snapshot:
    """Extract the session and weekly windows; raise ProbeError when nothing is recognised.

    Understands the one-line form ("Current week (all models): 45% used · resets Dec 2 at 6pm (Europe/Berlin)")
    and the block form of the interactive view (header line, bar line with "45% used", "Resets ..." line).
    """
    found: Dict[str, Tuple[float, str]] = {}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        match = _LINE.match(line)
        if match:
            found.setdefault(_window_name(match.group(1)), (float(match.group(2)), match.group("rest")))
            continue
        header = _HEADER.match(line)
        if not header:
            continue
        used: Optional[float] = None
        rest = ""
        for follow in lines[i + 1:i + 4]:
            if _HEADER.match(follow) or _LINE.match(follow):
                break
            used_match = _USED.search(follow)
            if used_match and used is None:
                used = float(used_match.group(1))
                rest += " " + used_match.group("rest")
            elif _RESETS.search(follow):
                rest += " " + follow.strip()
        if used is not None:
            found.setdefault(_window_name(header.group(1)), (used, rest))
    windows: Dict[str, Window] = {}
    for name, (used, rest) in found.items():
        resets_at = parse_reset(rest, now)
        if resets_at is None and previous is not None and name in previous.windows:
            known = previous.windows[name].resets_at
            resets_at = known if known > now else None
        if resets_at is not None:
            windows[name] = Window(name, used, resets_at)
    if not windows:
        raise ProbeError("unrecognised /usage output")
    return Snapshot(observed_at=int(now), source=SOURCE_PROBE, windows=windows)


def probe(now: float, previous: Optional[Snapshot] = None) -> Snapshot:
    claude = find_claude()
    if not claude:
        raise ProbeError("claude CLI not found")
    return parse_usage_text(run_probe(claude), now, previous)

