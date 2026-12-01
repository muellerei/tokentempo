"""settings_tool schreibt nur bei geänderten Daten."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import settings_tool  # noqa: E402

OLD = 1_000_000_000


class SettingsToolTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="settings-tool-"))
        self.settings = self.dir / "settings.json"
        self.config = self.dir / "config.json"

    def run_quiet(self, fn, *args) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            fn(*args)

    def age(self, path: Path) -> None:
        os.utime(path, (OLD, OLD))

    def mtime(self, path: Path) -> float:
        return path.stat().st_mtime

    def test_install_twice_same_command_keeps_mtime(self) -> None:
        self.run_quiet(settings_tool.install, self.settings, "tokentempo statusline", self.config)
        self.age(self.settings)
        self.run_quiet(settings_tool.install, self.settings, "tokentempo statusline", self.config)
        self.assertEqual(self.mtime(self.settings), OLD)

    def test_install_with_other_command_changes_file(self) -> None:
        self.run_quiet(settings_tool.install, self.settings, "tokentempo statusline", self.config)
        self.age(self.settings)
        self.run_quiet(settings_tool.install, self.settings, "tokentempo statusline --x", self.config)
        self.assertNotEqual(self.mtime(self.settings), OLD)
        self.assertEqual(json.loads(self.settings.read_text())["statusLine"]["command"], "tokentempo statusline --x")

    def test_uninstall_without_entry_leaves_file_untouched(self) -> None:
        self.settings.write_text(json.dumps({"a": 1}), encoding="utf-8")
        self.age(self.settings)
        self.run_quiet(settings_tool.uninstall, self.settings, "tokentempo statusline", self.config)
        self.assertEqual(self.mtime(self.settings), OLD)

    def test_uninstall_with_entry_changes_file(self) -> None:
        self.run_quiet(settings_tool.install, self.settings, "tokentempo statusline", self.config)
        self.age(self.settings)
        self.run_quiet(settings_tool.uninstall, self.settings, "tokentempo statusline", self.config)
        self.assertNotEqual(self.mtime(self.settings), OLD)
        self.assertNotIn("statusLine", json.loads(self.settings.read_text()))

    def test_config_not_rewritten_when_chain_unchanged(self) -> None:
        self.settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "other.sh"}}), encoding="utf-8")
        self.run_quiet(settings_tool.install, self.settings, "tokentempo statusline", self.config)
        self.age(self.config)
        settings_tool.save(self.config, settings_tool.load(self.config))
        self.assertEqual(self.mtime(self.config), OLD)

    def test_save_creates_missing_file(self) -> None:
        settings_tool.save(self.settings, {})
        self.assertTrue(self.settings.exists())


if __name__ == "__main__":
    unittest.main()
