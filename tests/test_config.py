import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import cli
from helpers import TempHomeTestCase
from tokentempo import app, config as config_module, paths
from tokentempo.config import Config, load_config
from tokentempo.jsonio import write_json_atomic


class DefaultSharedCachesTests(unittest.TestCase):
    """No path from the author's machine ships as a default."""

    def test_default_shared_caches_is_empty(self) -> None:
        self.assertEqual(tuple(config_module.DEFAULT_SHARED_CACHES), ())

    def test_fresh_config_has_no_shared_caches(self) -> None:
        self.assertEqual(Config().shared_caches, [])


class AnnouncedPeriodsSettingTests(TempHomeTestCase):
    def test_a_missing_key_or_an_invalid_value_means_on(self) -> None:
        for name, raw in (("no file", None), ("old file", {"language": "de"}),
                          ("text", {"announced_periods": "off"}), ("number", {"announced_periods": 0})):
            with self.subTest(name):
                if raw is not None:
                    write_json_atomic(paths.config_file(), raw)
                self.assertIs(load_config().announced_periods, True)
        write_json_atomic(paths.config_file(), {"announced_periods": False})
        self.assertIs(load_config().announced_periods, False)


class DetectedPeriodsSettingTests(TempHomeTestCase):
    def test_on_until_switched_off(self) -> None:
        self.assertIs(load_config().detected_periods, True)
        write_json_atomic(paths.config_file(), {"detected_periods": False})
        self.assertIs(load_config().detected_periods, False)


class CollectNamesSettingTests(TempHomeTestCase):
    """Where the file cannot say what was chosen, no names are stored."""

    def test_a_missing_file_or_key_means_on(self) -> None:
        self.assertIs(load_config().collect_names, True)
        write_json_atomic(paths.config_file(), {"language": "de"})
        self.assertIs(load_config().collect_names, True)

    def test_a_damaged_file_or_another_value_means_off(self) -> None:
        for content in (b"", b"{", b"\xff", b"[]", b"null", b"0", b'"off"', b"[" * 100000,
                        b'{"collect_names": "off"}', b'{"collect_names": 0}', b'{"collect_names": null}'):
            with self.subTest(content=content[:40]):
                paths.config_file().write_bytes(content)
                self.assertIs(load_config().collect_names, False)

    def test_an_unreadable_file_means_off(self) -> None:
        paths.config_file().mkdir()
        self.assertIs(load_config().collect_names, False)

    def test_changing_another_setting_is_refused_and_the_names_stay_off(self) -> None:
        paths.config_file().write_text("{")
        with self.assertRaises(SystemExit):
            app.set_config("language", "de")
        self.assertEqual(paths.config_file().read_text(), "{")
        self.assertIs(load_config().collect_names, False)

    def test_the_other_settings_keep_their_defaults(self) -> None:
        paths.config_file().write_text("{")
        self.assertEqual(load_config(), Config(collect_names=False))


def make_damaged(kind: str) -> None:
    """Leave one kind of unusable config.json behind."""
    path = paths.config_file()
    contents = {"comma": b'{\n  "language": "de",,\n  "bar_mode": "full"\n}', "truncated": b'{\n  "language": "d',
                "empty": b"", "blank": b" \n", "array": b"[]", "null": b"null", "latin1": b'{"language": "\xfc"}',
                "deep": b"[" * 100000}
    if kind in contents:
        path.write_bytes(contents[kind])
    elif kind == "folder":
        path.mkdir()
    elif kind == "dangling":
        path.symlink_to(path.parent / "nowhere.json")
    elif kind == "no_rights":
        path.write_text("{}")
        path.chmod(0)


DAMAGED = ("comma", "truncated", "empty", "blank", "array", "null", "latin1", "deep", "folder", "dangling",
           "no_rights")


def snapshot() -> object:
    """What lies at config.json: the link target, the folder, the bytes or nothing but the mode."""
    path = paths.config_file()
    if path.is_symlink():
        return ("link", os.readlink(path))
    if path.is_dir():
        return "folder"
    mode = path.stat().st_mode & 0o777
    if not mode:
        return ("mode", mode)
    return ("file", path.read_bytes())


class StrictReaderTests(TempHomeTestCase):
    def test_a_missing_file_is_an_empty_object(self) -> None:
        self.assertEqual(config_module.read_raw_config(), {})

    def test_the_object_comes_as_it_is(self) -> None:
        write_json_atomic(paths.config_file(), {"language": 5, "other": [1]})
        self.assertEqual(config_module.read_raw_config(), {"language": 5, "other": [1]})

    def test_each_kind_of_damage_is_named(self) -> None:
        reasons = {"comma": "damaged", "truncated": "damaged", "empty": "no_object", "blank": "no_object",
                   "array": "no_object", "null": "no_object", "latin1": "unreadable", "deep": "unreadable",
                   "folder": "unreadable", "dangling": "unreadable", "no_rights": "unreadable"}
        for kind in DAMAGED:
            with self.subTest(kind):
                make_damaged(kind)
                with self.assertRaises(config_module.ConfigError) as raised:
                    config_module.read_raw_config()
                self.assertEqual(raised.exception.reason, reasons[kind])
                self.assertEqual(load_config(), Config(collect_names=False))
                remove_config()

    def test_a_json_error_names_line_and_column(self) -> None:
        make_damaged("comma")
        with self.assertRaises(config_module.ConfigError) as raised:
            config_module.read_raw_config()
        self.assertEqual((raised.exception.line, raised.exception.column), (2, 20))


def remove_config() -> None:
    path = paths.config_file()
    if path.is_dir() and not path.is_symlink():
        path.rmdir()
    else:
        path.unlink()


class SetOneKeyTests(TempHomeTestCase):
    def stored(self) -> dict:
        return json.loads(paths.config_file().read_text())

    def test_only_the_one_key_changes(self) -> None:
        before = {"chain_statusline_command": "echo chain", "newer_setting": {"a": 1}, "app_costs": True,
                  "agent_min_confidence": 5, "collect_names": "off", "agent_guard_enable": False}
        write_json_atomic(paths.config_file(), before)
        app.set_config("language", "de")
        self.assertEqual(self.stored(), {**before, "language": "de"})
        self.assertIs(load_config().collect_names, False)

    def test_a_first_change_writes_one_key(self) -> None:
        for key, value, stored in (("language", "en", "en"), ("api_fallback", "on", True),
                                   ("stale_after_minutes", "7", 7), ("shared_caches", "none", []),
                                   ("agent_min_confidence", "0.7", 0.7)):
            with self.subTest(key):
                self.assertTrue(app.set_config(key, value).startswith(f"{key} = "))
                self.assertEqual(self.stored(), {key: stored})
                remove_config()

    def test_a_method_name_is_no_setting(self) -> None:
        with self.assertRaises(SystemExit):
            app.set_config("to_dict", "x")
        self.assertFalse(paths.config_file().exists())

    def test_an_unreadable_file_is_refused_and_stays(self) -> None:
        for kind in DAMAGED:
            with self.subTest(kind):
                make_damaged(kind)
                before = snapshot()
                with self.assertRaises(SystemExit) as raised:
                    app.set_config("api_fallback", "on")
                text = raised.exception.code
                self.assertIsInstance(text, str)  # exit code 1
                self.assertIn("tokentempo doctor", text)
                self.assertNotIn(self._tmp.name, text)
                self.assertLess(len(text), 200)
                self.assertEqual(snapshot(), before)
                remove_config()

    def test_the_refusal_names_the_place(self) -> None:
        make_damaged("comma")
        for language, words in (("de", "Zeile 2, Spalte 20"), ("en", "line 2, column 20")):
            with self.subTest(language), mock.patch.object(app, "detect_language", return_value=language):
                with self.assertRaises(SystemExit) as raised:
                    app.set_config("api_fallback", "on")
                self.assertIn(words, raised.exception.code)


class LanguageSettingTests(TempHomeTestCase):
    """`language` takes exactly `auto`, `de` or `en`; anything else is an error and changes nothing."""

    def test_the_three_values_are_saved(self) -> None:
        for value in ("de", "en", "auto"):
            with self.subTest(value=value):
                app.set_config("language", value)
                self.assertEqual(load_config().language, value)

    def test_anything_else_is_refused_and_keeps_the_old_value(self) -> None:
        app.set_config("language", "de")
        for bad in ("xx", "DE", "En", "", "fr", "auto "):
            with self.subTest(value=bad):
                with self.assertRaises(SystemExit) as raised:
                    app.set_config("language", bad)
                self.assertIn("invalid value for language", str(raised.exception))
                self.assertEqual(load_config().language, "de")

    def test_the_command_line_ends_with_an_error_for_an_unknown_value(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            cli.main(["config", "language", "xx"])
        self.assertNotIn(raised.exception.code, (0, None))


if __name__ == "__main__":
    unittest.main()
