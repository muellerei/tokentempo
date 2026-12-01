#!/usr/bin/env python3
"""Install or remove the tokentempo statusline in Claude Code's settings.json.

Usage:
  settings_tool.py install   SETTINGS_JSON COMMAND CONFIG_JSON
  settings_tool.py uninstall SETTINGS_JSON COMMAND CONFIG_JSON
An existing foreign statusline command is kept and chained (shown instead of ours).
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

MARKER = "tokentempo"


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def save(path: Path, data: dict) -> bool:
    """Write data; leave the file untouched (mtime included) when the content is unchanged."""
    if path.exists():
        try:
            if load(path) == data:
                return False
        except (OSError, ValueError):
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return True


def install(settings_path: Path, command: str, config_path: Path) -> None:
    settings = load(settings_path)
    original = json.loads(json.dumps(settings))
    existing = settings.get("statusLine") or {}
    existing_cmd = existing.get("command", "") if isinstance(existing, dict) else ""
    if existing_cmd and MARKER not in existing_cmd:
        config = load(config_path)
        config["chain_statusline_command"] = existing_cmd
        save(config_path, config)
        print(f"Existing statusline kept and chained: {existing_cmd}")
    settings["statusLine"] = {"type": "command", "command": command, "padding": 0}
    if settings != original:
        if settings_path.exists():
            shutil.copy2(settings_path, settings_path.with_name(settings_path.name + f".bak-{MARKER}"))
        save(settings_path, settings)
    print(f"Statusline configured in {settings_path}")


def uninstall(settings_path: Path, command: str, config_path: Path) -> None:
    settings = load(settings_path)
    current = settings.get("statusLine") or {}
    if not (isinstance(current, dict) and MARKER in current.get("command", "")):
        print("Statusline is not ours, left unchanged.")
        return
    chained = load(config_path).get("chain_statusline_command", "")
    if chained:
        settings["statusLine"] = {"type": "command", "command": chained, "padding": 0}
        print(f"Previous statusline restored: {chained}")
    else:
        settings.pop("statusLine", None)
        print("Statusline removed.")
    save(settings_path, settings)


def main() -> int:
    if len(sys.argv) != 5 or sys.argv[1] not in ("install", "uninstall"):
        print(__doc__)
        return 2
    action, settings, command, config = sys.argv[1:]
    (install if action == "install" else uninstall)(Path(settings).expanduser(), command, Path(config).expanduser())
    return 0


if __name__ == "__main__":
    sys.exit(main())
