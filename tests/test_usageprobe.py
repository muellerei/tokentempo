from __future__ import annotations

import unittest
from datetime import datetime

from tokentempo.model import Snapshot, Window
from tokentempo.usageprobe import ProbeError, parse_reset, parse_usage_text

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

BERLIN = ZoneInfo("Europe/Berlin") if ZoneInfo else None
NOW = datetime(2026, 11, 29, 3, 0, tzinfo=BERLIN).timestamp()

SAMPLE = """Current session: 2% used · resets 7pm (Europe/Berlin)
Current week (all models): 45% used · resets Dec 2 at 6pm (Europe/Berlin)
Current week (Opus): 0% used · resets Dec 2 at 6pm (Europe/Berlin)

Last 24h: 120 requests in 4 sessions"""


@unittest.skipIf(ZoneInfo is None, "zoneinfo not available")
class UsageProbeTests(unittest.TestCase):
    def test_parses_session_and_week(self) -> None:
        snap = parse_usage_text(SAMPLE, NOW)
        self.assertEqual(snap.windows["seven_day"].used_pct, 45)
        self.assertEqual(snap.windows["seven_day"].resets_at, datetime(2026, 12, 2, 18, 0, tzinfo=BERLIN).timestamp())
        self.assertEqual(snap.windows["five_hour"].resets_at, datetime(2026, 11, 29, 19, 0, tzinfo=BERLIN).timestamp())

    def test_time_only_reset_rolls_to_tomorrow(self) -> None:
        self.assertEqual(parse_reset("· resets 2:30am (Europe/Berlin)", NOW),
                         datetime(2026, 11, 30, 2, 30, tzinfo=BERLIN).timestamp())

    def test_year_rollover(self) -> None:
        late = datetime(2026, 12, 30, 12, 0, tzinfo=BERLIN).timestamp()
        self.assertEqual(parse_reset("resets Jan 2 at 9am (Europe/Berlin)", late),
                         datetime(2027, 1, 2, 9, 0, tzinfo=BERLIN).timestamp())

    def test_unknown_reset_uses_previous_window(self) -> None:
        previous = Snapshot(int(NOW) - 600, "statusline", {"seven_day": Window("seven_day", 44, int(NOW) + 86400)})
        snap = parse_usage_text("Current week (all models): 45% used · resets soon", NOW, previous)
        self.assertEqual(snap.windows["seven_day"].resets_at, int(NOW) + 86400)

    def test_block_form_of_interactive_view(self) -> None:
        text = """Settings  Status  Config  Usage  Stats

Current week (all models)
███████████░░░░░░░░░░  45% used
Resets Dec 2 at 6pm (Europe/Berlin)

What's contributing to your usage?
77%  Run fewer sessions at once"""
        snap = parse_usage_text(text, NOW)
        self.assertEqual(list(snap.windows), ["seven_day"])
        self.assertEqual(snap.windows["seven_day"].used_pct, 45)
        self.assertEqual(snap.windows["seven_day"].resets_at, datetime(2026, 12, 2, 18, 0, tzinfo=BERLIN).timestamp())

    def test_unrecognised_output_raises(self) -> None:
        with self.assertRaises(ProbeError):
            parse_usage_text("Something else entirely", NOW)


if __name__ == "__main__":
    unittest.main()
