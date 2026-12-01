"""Number and placeholder formats of the translator."""

from __future__ import annotations

import unittest

from helpers import TempHomeTestCase  # noqa: F401  (puts src on the path)

from tokentempo.i18n import Translator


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

    def test_integer_groups_thousands(self) -> None:
        self.assertEqual((Translator("de").integer(1234567.4), Translator("en").integer(1234567.4)),
                         ("1.234.567", "1,234,567"))


if __name__ == "__main__":
    unittest.main()
