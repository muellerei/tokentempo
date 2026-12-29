import sys
import unittest
from pathlib import Path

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
