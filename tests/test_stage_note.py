"""The note above the week curve: where the week most likely ends and where in the worst case."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from helpers import TempHomeTestCase  # noqa: F401  (puts src on the path)

from tokentempo.forecast import Forecast
from tokentempo.i18n import STRINGS, Translator
from tokentempo.render import stage_note, weeks_chart


def fc(point=80.0, high=95.0, status="room") -> Forecast:
    return Forecast(window="seven_day", used=40.0, elapsed=50.0, status=status, stage=2, point=point,
                    high=high, measured_days=5.0, log_weeks=3, confidence=0.9, weeks_of_history=3, accuracy=4.0)


class StageNoteTests(unittest.TestCase):
    def de(self, **kw) -> str:
        return stage_note(Translator("de"), fc(**kw))

    def test_normal_case_in_german_and_english(self) -> None:
        self.assertEqual(self.de(), "Beim Reset wahrscheinlich 80 %, im ungünstigen Fall 95 %.")
        self.assertEqual(stage_note(Translator("en"), fc()), "Likely 80 % at the reset, 95 % in the worst case.")

    def test_limit_reached_in_the_worst_case(self) -> None:
        self.assertEqual(self.de(point=90.0, high=120.0),
                         "Beim Reset wahrscheinlich 90 %, im ungünstigen Fall ist das Limit vor dem Reset erreicht.")
        self.assertEqual(stage_note(Translator("en"), fc(point=90.0, high=120.0)),
                         "Likely 90 % at the reset, in the worst case the limit is reached before the reset.")

    def test_without_an_upper_edge_only_the_point(self) -> None:
        self.assertEqual(self.de(high=None), "Beim Reset wahrscheinlich 80 %.")
        self.assertEqual(stage_note(Translator("en"), fc(high=None)), "Likely 80 % at the reset.")

    def test_half_values_round_up_and_the_limit_check_uses_the_rounded_value(self) -> None:
        self.assertEqual(self.de(point=52.5, high=60.5), "Beim Reset wahrscheinlich 53 %, im ungünstigen Fall 61 %.")
        self.assertIn("Limit vor dem Reset erreicht", self.de(point=90.0, high=99.6))
        self.assertIn("im ungünstigen Fall 99 %", self.de(point=90.0, high=99.4))

    def test_limited_has_no_sentence(self) -> None:
        self.assertEqual(self.de(status="limited"), "")

    def test_nothing_learned_is_not_shown(self) -> None:
        for lang in ("de", "en"):
            text = stage_note(Translator(lang), fc())
            for word in ("Gelernt", "Learned", "±", "confidence"):
                self.assertNotIn(word, text)

    def test_early_text_stays(self) -> None:
        self.assertIn("gerade erst begonnen", self.de(status="early"))

    def test_ui_uses_the_same_german_words(self) -> None:
        js = (Path(__file__).resolve().parent.parent / "app" / "ui" / "weektext.js").read_text(encoding="utf-8")
        for key, text in STRINGS["de"].items():
            if key.startswith("note."):
                for piece in re.split(r"\{[a-z]+\}", text):
                    if piece.strip():
                        self.assertIn(piece, js, f"{key}: {piece!r} missing in weektext.js")


class WeeksChartNoteTests(unittest.TestCase):
    def chart(self, lang="de", status="room", estimated=False) -> str:
        week = fc(status=status)
        week.past_weeks = [(1_700_000_000 + i * 604800, 70.0 + i) for i in range(3)]
        week.estimated_weeks = [(1_700_000_000 - 604800, 60.0)] if estimated else []
        return weeks_chart(Translator(lang), week)

    def test_dashed_bar_and_its_sentence_come_together(self) -> None:
        out = self.chart()
        self.assertIn("stroke-dasharray", out)
        self.assertIn("Gestrichelter Balken: Prognose für diese Woche.", out)
        self.assertIn("Dashed bar: forecast for this week.", self.chart("en"))

    def test_early_has_no_dashed_bar_but_says_the_forecast_follows(self) -> None:
        out = self.chart(status="early")
        self.assertNotIn("stroke-dasharray", out)
        self.assertNotIn("Gestrichelter Balken", out)
        self.assertIn("Diese Woche: Prognose folgt, dann als gestrichelter Balken.", out)
        self.assertIn("This week: forecast follows, then as a dashed bar.", self.chart("en", status="early"))

    def test_hatched_sentence_only_with_estimated_weeks_and_after_the_first_sentence(self) -> None:
        self.assertNotIn("Schraffiert", self.chart())
        out = self.chart(estimated=True)
        self.assertLess(out.index("Gestrichelter Balken"), out.index("Schraffiert"))
        early = self.chart(status="early", estimated=True)
        self.assertLess(early.index("Prognose folgt"), early.index("Schraffiert"))


if __name__ == "__main__":
    unittest.main()
