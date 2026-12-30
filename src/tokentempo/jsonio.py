"""Small helpers for robust JSON file handling."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Union


# Control characters (C0, DEL, C1) and bidi/invisible formatting characters: they forge terminal output and rows.
_UNSAFE_TEXT = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")


TEMP_PREFIX = ".tmp-"  # of the files `write_atomic` swaps in; a killed write leaves one behind


def safe_text(value: Any) -> str:
    """Text for a terminal: every control or bidi character of a foreign value becomes ``?``."""
    return _UNSAFE_TEXT.sub("?", str(value))


def encodable(text: str) -> str:
    """Lone surrogates (bytes of a file name that are no text), which neither UTF-8 nor SQLite takes, become ``?``."""
    return text.encode("utf-8", "replace").decode("utf-8")


def read_json(path: Path, default: Any = None) -> Any:
    """Read a JSON file; return ``default`` if it is missing or invalid."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError, RecursionError):  # deep nesting raises RecursionError
        return default


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Lines of a JSONL file as dicts; an unreadable file or lines that are not objects give nothing."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def nonempty_str(value: object) -> Optional[str]:
    """The value if it is a non-empty string, else None."""
    return value if isinstance(value, str) and value else None


def write_atomic(path: Path, content: Union[str, bytes], mode: Optional[int] = None) -> None:
    """Write through a temporary file in the same folder and swap it in, so readers never see a half-written file.

    The file is ``0600`` (``mkstemp``) unless ``mode`` says otherwise; a failed write leaves no temporary file behind.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content.encode("utf-8") if isinstance(content, str) else content)
        if mode is not None:
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_json_atomic(path: Path, data: Any) -> None:
    """Write JSON atomically so readers never see a half-written file."""
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
