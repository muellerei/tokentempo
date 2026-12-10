"""The rhythm heat map: own days of the log estimate, the note with the period, the frame and the tooltips."""

from __future__ import annotations

import re
import time
import unittest
from datetime import date, datetime, timedelta

from helpers import DAY, shaped_week  # noqa: F401  (puts src on the path)

from tokentempo.forecasts import _choose_rhythm
from tokentempo.i18n import Translator
from tokentempo.render import rhythm_chart

NOW = datetime(2026, 12, 9, 14, 30).timestamp()  # a Wednesday, local time
LOGS = {"start_hour": int(NOW // 3600) - 48, "values": [1.0] * 48}


def own_samples(days: int):
    """One sample per day on `days` distinct calendar days ending today."""
    resets_at = int(NOW) + 3 * DAY
    return [(int(NOW) - k * DAY, 10.0 + k, resets_at) for k in range(days)]


class OwnDaysTests(unittest.TestCase):
    def test_logs_without_own_measurement_carry_zero_own_days(self) -> None:
        result = _choose_rhythm([], LOGS, NOW)
        self.assertEqual(result["source"], "logs")
        self.assertEqual(result["own_days"], 0)

    def test_logs_carry_the_calendar_days_of_the_own_measurement(self) -> None:
        result = _choose_rhythm(own_samples(5), LOGS, NOW)
        self.assertEqual(result["source"], "logs")
        self.assertEqual(result["own_days"], 5)

    def test_own_measurement_has_neither_source_nor_own_days(self) -> None:
        result = _choose_rhythm(own_samples(14), LOGS, NOW)
        self.assertNotIn("source", result)
        self.assertNotIn("own_days", result)

    def test_own_measurement_below_14_days_without_logs_has_no_own_days(self) -> None:
        self.assertNotIn("own_days", _choose_rhythm(own_samples(3), None, NOW))


def matrix(value: float = 1.0, cell: "tuple[int, int] | None" = None, cell_value: float = 4.0):
    rows = [[value] * 24 for _ in range(7)]
    if cell:
        rows[cell[0]][cell[1]] = cell_value
    return rows


def chart(language: str, data: dict, now: float = NOW) -> str:
    return rhythm_chart(Translator(language), data, now)


OWN = {"matrix": matrix(cell=(1, 14)), "days": 20}
LOG = {"matrix": matrix(cell=(1, 14)), "days": 9, "source": "logs", "own_days": 4}


class RhythmChartTests(unittest.TestCase):
    def test_note_names_the_period_of_own_measurement(self) -> None:
        self.assertIn("Durchschnittliche Woche aus 20 Tagen Messung.", chart("de", OWN))
        self.assertIn("Average week from 20 days of measurement.", chart("en", OWN))

    def test_note_names_the_period_and_date_of_the_log_estimate(self) -> None:
        end = date(2026, 12, 9) + timedelta(days=14 - 4)  # 19 December
        self.assertIn(f"Summe aus 9 Tagen Claude-Code-Verlauf, vorläufig bis ca. {end:%d.%m}.", chart("de", LOG))
        self.assertIn("Sum of 9 days of Claude Code history, preliminary until about 19 Dec.", chart("en", LOG))

    def test_date_counts_from_the_own_days(self) -> None:
        zero = chart("en", {**LOG, "own_days": 0})
        self.assertIn("until about 23 Dec.", zero)
        done = chart("en", {**LOG, "own_days": 14})
        self.assertIn("until about 09 Dec.", done)
        over = chart("en", {**LOG, "own_days": 30})
        self.assertIn("until about 09 Dec.", over)

    def test_missing_own_days_count_as_zero(self) -> None:
        legacy = {k: v for k, v in LOG.items() if k != "own_days"}
        self.assertIn("until about 23 Dec.", chart("en", legacy))

    def test_current_hour_is_framed_once_without_taking_the_tooltip(self) -> None:
        out = chart("de", OWN)
        frames = re.findall(r'<rect[^>]*class="now"[^>]*/>', out)
        self.assertEqual(len(frames), 1)
        self.assertIn('fill="none"', frames[0])
        self.assertIn('stroke="var(--fg)"', frames[0])
        self.assertIn('pointer-events="none"', frames[0])
        left, cell_w = 26, (360 - 26 - 4) / 24
        # Wednesday = row 2, hour 14: the frame sits on that cell.
        self.assertIn(f'x="{left + 14 * cell_w:.1f}"', frames[0])
        self.assertIn('y="26"', frames[0])

    def test_frame_follows_weekday_and_hour_of_now(self) -> None:
        monday_midnight = datetime(2026, 12, 7, 0, 5).timestamp()
        out = chart("de", OWN, monday_midnight)
        self.assertIn(f'x="{26:.1f}"', re.search(r'<rect[^>]*class="now"[^>]*/>', out).group(0))
        self.assertIn('y="4"', re.search(r'<rect[^>]*class="now"[^>]*/>', out).group(0))

    def test_every_cell_has_a_title_with_weekday_hours_and_percent_of_the_peak(self) -> None:
        de, en = chart("de", OWN), chart("en", OWN)
        self.assertEqual(de.count("<title>"), 7 * 24)
        self.assertIn("<title>Di 14–15 Uhr: 100 %</title>", de)
        self.assertIn("<title>Mo 0–1 Uhr: 25 %</title>", de)
        self.assertIn("<title>Tue 14–15: 100 %</title>", en)
        self.assertIn("<title>Sun 23–24: 25 %</title>", en)

    def test_empty_cells_say_zero_percent(self) -> None:
        out = chart("en", {"matrix": matrix(0.0, (0, 0), 2.0), "days": 20})
        self.assertIn("<title>Mon 0–1: 100 %</title>", out)
        self.assertIn("<title>Mon 1–2: 0 %</title>", out)

    def test_note_says_what_the_frame_is(self) -> None:
        self.assertIn("Der Rahmen markiert die aktuelle Stunde.", chart("de", OWN))
        self.assertIn("The frame marks the current hour.", chart("en", LOG))


if __name__ == "__main__":
    unittest.main()
