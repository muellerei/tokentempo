"""Number and placeholder formats of the translator."""

from __future__ import annotations

import os
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import TempHomeTestCase  # noqa: F401  (puts src on the path)

from tokentempo.i18n import Translator, detect_language


class FormatTests(unittest.TestCase):
    def test_missing_values_are_a_plain_hyphen(self) -> None:
        for language in ("de", "en"):
            t = Translator(language)
            self.assertEqual((t.pct(None), t.number(None), t.integer(None), t.number("x"), t.number(True)),
                             ("-",) * 5)

    def test_number_follows_the_language(self) -> None:
        self.assertEqual((Translator("de").number(1.25, 2), Translator("en").number(1.25, 2)), ("1,25", "1.25"))

    def test_trim_drops_trailing_zeros(self) -> None:
        t = Translator("de")
        self.assertEqual((t.number(1.5, 2, trim=True), t.number(7.0, 4, trim=True), t.number(0.25, 4, trim=True)),
                         ("1,5", "7", "0,25"))

    def test_the_app_can_show_the_whole_text_of_a_kept_file(self) -> None:
        # The window cuts an answer at 300 characters, and what to do stands at the end of this one.
        for lang in ("de", "en"):
            self.assertLessEqual(len(Translator(lang)("forget.damaged_kept")), 300)

    def test_integer_groups_thousands(self) -> None:
        self.assertEqual((Translator("de").integer(1234567.4), Translator("en").integer(1234567.4)),
                         ("1.234.567", "1,234,567"))


class SystemLanguageTests(unittest.TestCase):
    """`auto` reads the system's preference file; `defaults` is only the fallback. Both are replaced here."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.preferences = Path(tmp.name) / "Library" / "Preferences" / ".GlobalPreferences.plist"
        self.preferences.parent.mkdir(parents=True)
        environ = mock.patch.dict(os.environ, {"HOME": tmp.name}, clear=True)
        environ.start()
        self.addCleanup(environ.stop)
        run = mock.patch("tokentempo.i18n.subprocess.run")
        self.defaults = run.start()
        self.addCleanup(run.stop)
        self.defaults_say("de-DE")

    def defaults_say(self, *languages: str) -> None:
        # The format of `defaults read -g AppleLanguages`: plain words stand without quotes.
        entries = ",\n".join(f"    {v}" if v.isalnum() else f'    "{v}"' for v in languages)
        self.defaults.return_value = subprocess.CompletedProcess(
            [], 0, stdout=f"(\n{entries}\n)\n" if languages else "(\n)\n", stderr="")

    def write(self, content: object, fmt=plistlib.FMT_BINARY) -> None:
        self.preferences.write_bytes(plistlib.dumps(content, fmt=fmt))

    def test_the_file_counts_and_defaults_is_not_started(self) -> None:
        self.defaults_say("en-US")
        for fmt in (plistlib.FMT_BINARY, plistlib.FMT_XML):
            with self.subTest(fmt=fmt):
                self.write({"AppleLanguages": ["de-DE"]}, fmt)
                self.assertEqual(detect_language(), "de")
        self.defaults.assert_not_called()

    def test_an_unusable_file_leaves_it_to_defaults(self) -> None:
        binary = plistlib.dumps({"AppleLanguages": ["en-US"]}, fmt=plistlib.FMT_BINARY)
        contents = {
            "missing": None,
            "broken binary": binary[:12],
            "broken xml": b'<?xml version="1.0"?><plist><dict><key>AppleLanguages</key>',
            "not a plist": b"garbage",
            "no dictionary": plistlib.dumps(["en-US"]),
            "no key": plistlib.dumps({"AppleLocale": "en_US"}),
            "no list": plistlib.dumps({"AppleLanguages": "en-US"}),
            "empty list": plistlib.dumps({"AppleLanguages": []}),
            "no usable entry": plistlib.dumps({"AppleLanguages": [7, "", True]}),
        }
        for name, content in contents.items():
            with self.subTest(name):
                if content is not None:
                    self.preferences.write_bytes(content)
                self.defaults.reset_mock()
                self.assertEqual(detect_language(), "de")
                self.defaults.assert_called_once()
                self.assertEqual(self.defaults.call_args.kwargs["timeout"], 2)

    def test_a_file_without_read_rights_leaves_it_to_defaults(self) -> None:
        self.write({"AppleLanguages": ["en-US"]})
        self.preferences.chmod(0)
        self.assertEqual(detect_language(), "de")

    def test_without_file_and_answer_the_environment_counts(self) -> None:
        self.defaults.side_effect = subprocess.TimeoutExpired("defaults", 2)
        self.assertEqual(detect_language(), "en")
        with mock.patch.dict(os.environ, {"LANG": "de_DE.UTF-8"}):
            self.assertEqual(detect_language(), "de")
            with mock.patch.dict(os.environ, {"LC_ALL": "en_US.UTF-8"}):
                self.assertEqual(detect_language(), "en")

    def test_the_first_language_of_the_list_that_tokentempo_speaks_counts(self) -> None:
        self.defaults_say("de-DE")
        for languages, expected in ((["de-DE"], "de"),
                                    (["fr-FR", "de-DE", "en-US"], "de"),
                                    (["gsw-CH", "de-CH"], "de"),
                                    (["en-DE", "de-DE"], "en"),
                                    (["den-CA", "en-CA"], "en"),
                                    (["DE_at"], "de"),
                                    ([7, "de-DE"], "de")):
            with self.subTest(languages=languages):
                self.write({"AppleLanguages": languages})
                self.assertEqual(detect_language(), expected)
        self.defaults.assert_not_called()

    def test_a_list_without_a_known_language_is_an_answer(self) -> None:
        self.write({"AppleLanguages": ["fr-FR"]})
        self.assertEqual(detect_language(), "en")
        for variable, value, expected in (("LANG", "de_DE.UTF-8", "de"), ("LANG", "de", "de"),
                                          ("LANG", "de.UTF-8", "de"), ("LANG", "C", "en"),
                                          ("LANG", "den_CA.UTF-8", "en"), ("LC_ALL", "de_DE", "de")):
            with self.subTest(value=value), mock.patch.dict(os.environ, {variable: value}):
                self.assertEqual(detect_language(), expected)
        self.defaults.assert_not_called()

    def test_the_list_of_languages_counts_not_the_region(self) -> None:
        self.write({"AppleLocale": "de_DE", "AppleLanguages": ["en-DE"]})
        self.assertEqual(detect_language(), "en")

    def test_the_answer_of_defaults_is_read_with_and_without_quotes(self) -> None:
        for languages, expected in ((("de",), "de"), (("fr", "de-DE"), "de"), (("fr-FR", "en", "de"), "en"),
                                    ((), "en")):
            with self.subTest(languages=languages):
                self.defaults_say(*languages)
                self.assertEqual(detect_language(), expected)
        self.assertEqual(self.defaults.call_args.args[0], ["defaults", "read", "-g", "AppleLanguages"])


if __name__ == "__main__":
    unittest.main()
