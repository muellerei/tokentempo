"""The note above the week curve: what the forecast learned from, in words, without a percentage."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from helpers import TempHomeTestCase  # noqa: F401  (puts src on the path)

from tokentempo.forecast import Forecast
from tokentempo.i18n import STRINGS, Translator
from tokentempo.render import stage_note


def fc(days=0.0, logs=0, status="room", accuracy=None) -> Forecast:
    return Forecast(window="seven_day", used=40.0, elapsed=50.0, status=status, stage=2, point=80.0,
                    measured_days=days, log_weeks=logs, confidence=0.9, weeks_of_history=3, accuracy=accuracy)


class StageNoteTests(unittest.TestCase):
    def de(self, **kw) -> str:
        return stage_note(Translator("de"), fc(**kw))

    def test_four_cases_in_german(self) -> None:
        self.assertEqual(self.de(days=12.0, logs=8),
                         "Gelernt aus 12 gemessenen Tagen und 8 Wochen Claude-Code-Verlauf (ohne claude.ai).")
        self.assertEqual(self.de(days=12.0), "Gelernt aus 12 gemessenen Tagen.")
        self.assertEqual(self.de(logs=8), "Gelernt aus 8 Wochen Claude-Code-Verlauf (ohne claude.ai).")
        self.assertEqual(self.de(), "Noch nichts gelernt, deshalb wird gleichmäßiges Tempo angenommen.")

    def test_singular_and_rounding(self) -> None:
        self.assertEqual(self.de(days=1.0), "Gelernt aus 1 gemessenen Tag.")
        self.assertEqual(self.de(days=0.3), "Gelernt aus 1 gemessenen Tag.")       # at least 1 when above 0
        self.assertEqual(self.de(days=2.4), "Gelernt aus 2 gemessenen Tagen.")
        self.assertEqual(self.de(logs=1), "Gelernt aus 1 Woche Claude-Code-Verlauf (ohne claude.ai).")

    def test_english(self) -> None:
        t = Translator("en")
        self.assertEqual(stage_note(t, fc(days=12.0, logs=8)),
                         "Learned from 12 measured days and 8 weeks of Claude Code history (without claude.ai).")
        self.assertEqual(stage_note(t, fc(days=1.0)), "Learned from 1 measured day.")
        self.assertEqual(stage_note(t, fc()), "Nothing learned yet, so an even pace is assumed.")

    def test_accuracy_sentence_only_with_a_value(self) -> None:
        self.assertTrue(self.de(days=5.0, accuracy=4.0).endswith(" Bisher im Schnitt ±4 Punkte daneben."))
        self.assertNotIn("±", self.de(days=5.0))

    def test_no_percentage_and_no_confidence_label(self) -> None:
        for kw in ({"days": 12.0, "logs": 8}, {"days": 5.0}, {"logs": 3}, {}):
            for lang in ("de", "en"):
                text = stage_note(Translator(lang), fc(**kw))
                self.assertNotIn("%", text)
                self.assertNotIn("Prognose-Sicherheit", text)
                self.assertNotIn("confidence", text.lower())

    def test_early_text_stays(self) -> None:
        self.assertIn("gerade erst begonnen", self.de(days=5.0, status="early"))

    def test_ui_uses_the_same_german_words(self) -> None:
        html = (Path(__file__).resolve().parent.parent / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        for key, text in STRINGS["de"].items():
            if key.startswith("note."):
                for piece in re.split(r"\{[a-z]+\}", text):
                    if piece.strip():
                        self.assertIn(piece, html, f"{key}: {piece!r} missing in index.html")


if __name__ == "__main__":
    unittest.main()
