"""Data sources: Claude Code statusline input and the (opt-in) OAuth usage endpoint."""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from . import __version__
from .model import FIVE_HOUR, SEVEN_DAY, SOURCE_API, SOURCE_SHARED_CACHE, SOURCE_STATUSLINE, Snapshot, Window

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
OAUTH_BETA_HEADER = "oauth-2025-04-20"
KEYCHAIN_SERVICE = "Claude Code-credentials"
CREDENTIALS_FILE = Path.home() / ".claude" / ".credentials.json"
USER_AGENT = f"tokentempo/{__version__}"
HTTP_TIMEOUT_SECONDS = 10


class SourceError(Exception):
    """A data source could not deliver usable data."""


class RateLimitedError(SourceError):
    """The usage endpoint answered with HTTP 429."""


def parse_timestamp(value: Any) -> Optional[int]:
    """Accept Unix seconds, Unix milliseconds or ISO 8601 strings."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds > 1e12:  # milliseconds
            seconds /= 1000.0
        return int(seconds)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            try:
                return parse_timestamp(float(text))
            except ValueError:
                return None
        if parsed.tzinfo is None:
            return None  # ambiguous, refuse rather than guess
        return int(parsed.timestamp())
    return None


def _window(name: str, used: Any, resets_at: Any, now: float) -> Optional[Window]:
    reset = parse_timestamp(resets_at)
    if reset is None or used is None or isinstance(used, bool):
        return None
    if reset <= now:
        return None  # a past reset says nothing about the current window; an idle session can still report one
    try:
        used_pct = float(used)
    except (TypeError, ValueError):
        return None
    return Window(name, max(0.0, used_pct), reset)


def parse_statusline(payload: Any, now: Optional[float] = None) -> Optional[Snapshot]:
    """Extract rate limits from the JSON that Claude Code passes to a statusline command.

    Returns None when the payload carries no rate limit data (e.g. API key users,
    or before the first API response of a session).
    """
    if not isinstance(payload, dict):
        return None
    current = now if now is not None else time.time()
    limits = payload.get("rate_limits")
    if not isinstance(limits, dict):
        return None
    windows: Dict[str, Window] = {}
    for name in (FIVE_HOUR, SEVEN_DAY):
        raw = limits.get(name)
        if isinstance(raw, dict):
            window = _window(name, raw.get("used_percentage"), raw.get("resets_at"), current)
            if window:
                windows[name] = window
    if not windows:
        return None
    return Snapshot(observed_at=int(current),
                    source=SOURCE_STATUSLINE, windows=windows)


def parse_usage_response(payload: Any, now: Optional[float] = None) -> Snapshot:
    """Parse the response of the OAuth usage endpoint."""
    if not isinstance(payload, dict):
        raise SourceError("unexpected usage response")
    current = now if now is not None else time.time()
    windows: Dict[str, Window] = {}
    for name in (FIVE_HOUR, SEVEN_DAY):
        raw = payload.get(name)
        if isinstance(raw, dict):
            window = _window(name, raw.get("utilization"), raw.get("resets_at"), current)
            if window:
                windows[name] = window
    if not windows:
        raise SourceError("usage response contains no known windows")
    return Snapshot(observed_at=int(current),
                    source=SOURCE_API, windows=windows)


def read_shared_cache(candidates: Iterable[str], now: float, max_age_seconds: float) -> Optional[Snapshot]:
    """Reuse a usage-endpoint response another local tool has already cached (no network).

    Some statusline scripts store the raw endpoint JSON in a file. Reading that file costs
    nothing and avoids a second request. The file's modification time is taken as the time
    of the reading; files older than max_age_seconds or with unknown content are ignored.
    The freshest valid file wins.
    """
    best: Optional[Snapshot] = None
    for candidate in candidates:
        path = Path(candidate).expanduser()
        try:
            mtime = path.stat().st_mtime
            if now - mtime > max_age_seconds or not path.is_file():
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            snapshot = parse_usage_response(payload, now=now)  # drops windows that have already reset
            snapshot.observed_at = int(min(mtime, now))
        except (OSError, ValueError, SourceError):
            continue
        snapshot.source = SOURCE_SHARED_CACHE
        if best is None or snapshot.observed_at > best.observed_at:
            best = snapshot
    return best


def read_credentials() -> Optional[Dict[str, Any]]:
    """Read Claude Code's OAuth credentials from the macOS Keychain or the credentials file.

    macOS asks the user once for permission before granting Keychain access.
    """
    raw: Optional[str] = None
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        if result.returncode == 0:
            raw = result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        raw = None
    if not raw:
        try:
            raw = CREDENTIALS_FILE.read_text(encoding="utf-8")
        except OSError:
            return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    return oauth if isinstance(oauth, dict) else None


def plan_label(credentials: Optional[Dict[str, Any]]) -> Optional[str]:
    """Human readable plan name from subscriptionType and rateLimitTier, if known."""
    if not credentials:
        return None
    subscription = str(credentials.get("subscriptionType") or "").strip()
    tier = str(credentials.get("rateLimitTier") or "").lower()
    if not subscription:
        return None
    label = subscription.capitalize()
    for suffix in ("20x", "5x"):
        if suffix in tier:
            label = f"{label} {suffix}"
            break
    return label


def fetch_usage(credentials: Dict[str, Any], now: Optional[float] = None) -> Snapshot:
    """Query the OAuth usage endpoint (read only, consumes no tokens).

    The access token is never refreshed here: refreshing would rotate tokens owned
    by Claude Code. An expired token simply means "no data until Claude Code runs".
    """
    token = credentials.get("accessToken")
    if not token:
        raise SourceError("no access token")
    expires_at = parse_timestamp(credentials.get("expiresAt"))
    current = now if now is not None else time.time()
    if expires_at is not None and expires_at <= current:
        raise SourceError("access token expired")
    request = urllib.request.Request(
        USAGE_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": OAUTH_BETA_HEADER,
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise RateLimitedError("usage endpoint rate limited") from exc
        raise SourceError(f"usage endpoint returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SourceError(f"usage endpoint not reachable: {exc}") from exc
    return parse_usage_response(payload, now=current)
