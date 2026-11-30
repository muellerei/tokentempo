"""Core data types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

FIVE_HOUR = "five_hour"
SEVEN_DAY = "seven_day"
WINDOW_SECONDS = {FIVE_HOUR: 5 * 3600, SEVEN_DAY: 7 * 24 * 3600}

SOURCE_STATUSLINE = "statusline"
SOURCE_API = "api"
SOURCE_SHARED_CACHE = "shared-cache"


@dataclass(frozen=True)
class Window:
    """One rate limit window as reported by Claude."""

    name: str
    used_pct: float
    resets_at: int  # Unix epoch seconds

    @property
    def length(self) -> int:
        return WINDOW_SECONDS[self.name]

    @property
    def starts_at(self) -> int:
        return self.resets_at - self.length

    def elapsed_pct(self, now: float) -> float:
        elapsed = (now - self.starts_at) / self.length * 100.0
        return max(0.0, min(100.0, elapsed))


@dataclass
class Snapshot:
    """Usage of all known windows at one point in time."""

    observed_at: int
    source: str
    windows: Dict[str, Window] = field(default_factory=dict)
    plan: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "observed_at": self.observed_at,
            "source": self.source,
            "plan": self.plan,
            "windows": {
                name: {"used_pct": w.used_pct, "resets_at": w.resets_at}
                for name, w in self.windows.items()
            },
        }

    @classmethod
    def from_dict(cls, data: Any) -> Optional["Snapshot"]:
        if not isinstance(data, dict):
            return None
        try:
            windows = {}
            for name, raw in (data.get("windows") or {}).items():
                if name not in WINDOW_SECONDS:
                    continue
                windows[name] = Window(name, float(raw["used_pct"]), int(raw["resets_at"]))
            return cls(
                observed_at=int(data["observed_at"]),
                source=str(data.get("source") or ""),
                windows=windows,
                plan=data.get("plan"),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def active_windows(self, now: float) -> Dict[str, Window]:
        """Windows whose reset lies in the future."""
        return {n: w for n, w in self.windows.items() if w.resets_at > now}
