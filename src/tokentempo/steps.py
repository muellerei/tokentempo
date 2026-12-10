"""What every step of ``setup`` and ``teardown`` hands back, and how they run commands.

A leaf module: ``installer`` (the flow) and ``claude_config`` (the entries in files of Claude Code) both build on it, so
neither has to import the other.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from typing import Callable, List, Sequence, Tuple

Runner = Callable[..., Tuple[int, str]]


# ---------------------------------------------------------------- output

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


def info(text: str) -> Line:
    return Line("", "", text)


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
