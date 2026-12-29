"""Periods in which a percent brought more or fewer tokens than usual: the search, what is held, what is left out."""

from __future__ import annotations

import functools
import random
import unittest
from unittest import mock

from helpers import DAY, WEEK
from tokentempo import changes
from tokentempo.changes import Finding

HOUR = 3600
T0 = 1_790_000_000 // DAY * DAY  # a midnight
H0 = T0 // HOUR
SEEDS = range(1, 6)
OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-6"
CHANGE = 28 * 24  # hour index at which the changed tariff begins in most histories


def usual(day: int) -> float:
    return 1.0


def trajectory(seed: int, days: int, tariff=usual, more=usual):
    """Percent gained and tokens (millions) of every hour: 60 points and 360 million tokens a week,
    each day from 08 to 20 UTC, whole percent, 13 % noise per day."""
    noise = random.Random(seed)
    carry, gains, tokens = 0.0, [], []
    for day in range(days):
        z = noise.lognormvariate(0, .13)
        for hour in range(24):
            active = 8 <= hour < 20
            carry += 60 / 84 * z * tariff(day) if active else 0
            whole = int(carry)
            carry -= whole
            gains.append(whole)
            tokens.append(360 / 84 * more(day) if active else 0)
    return gains, tokens


def week_samples(gains, scale: float = 1.0):
    """What the collector would have stored: the start of each window and every change within it."""
    samples = []
    for week in range(0, len(gains), 168):
        start = T0 + week * HOUR
        reset = start + WEEK
        samples.append((start + 60, 0.0, reset))
        total = 0.0
        for h, gain in enumerate(gains[week:week + 168]):
            total += gain
            if gain:
                samples.append((start + (h + 1) * HOUR, min(100.0, total * scale), reset))
    return samples


def token_hours(tokens, model=OPUS):
    return [(H0 + h, model(h // 24) if callable(model) else model, t) for h, t in enumerate(tokens) if t]


def measured(gains, tokens, model=OPUS, scale: float = 1.0, five=(), complete: int = T0, **own):
    return changes.measured_hours(week_samples(gains, scale), five, token_hours(tokens, model), complete,
                                  T0 + len(gains) * HOUR, **own)


def find(gains, tokens, **kw):
    """What one run at the end of the history lists, as (start, end, factor, running), hours since its start."""
    first, percent, used = measured(gains, tokens, **kw)
    listed, _ = changes.update(first, percent, used, H0 + len(gains), [])
    return [(f.start - H0, f.end - H0, f.factor, running) for f, running in listed]


@functools.lru_cache(maxsize=None)
def changed(seed: int, days: int, factor: float, until: int = 10_000):
    """Four usual weeks, then `factor` from day 28 to `until`, seen after `days` days."""
    gains, tokens = trajectory(seed, days, lambda d: factor if 28 <= d < until else 1.0)
    return find(gains, tokens), tokens


def active_between(tokens, a: int, b: int) -> int:
    """Hours with usage between two hour indices; hours without do not say where a change was."""
    return sum(1 for t in tokens[min(a, b):max(a, b)] if t)


class SearchTests(unittest.TestCase):
    def assert_near(self, tokens, found: int, true: int) -> None:
        self.assertLessEqual(active_between(tokens, found, true), 24, (found, true))

    def one_over_the_change(self, listed, until: int = 42 * 24):
        over = [f for f in listed if f[0] < until and CHANGE < f[1]]
        self.assertEqual(len(over), 1, listed)
        return over[0]

    def test_a_cheaper_period_is_found_running_and_after_its_end(self) -> None:
        for seed in SEEDS:
            with self.subTest(seed=seed):
                listed, tokens = changed(seed, 31, .5)
                start, _, factor, running = self.one_over_the_change(listed)
                self.assertTrue(running)
                self.assert_near(tokens, start, CHANGE)
                self.assertTrue(.42 <= factor <= .58, factor)

                listed, tokens = changed(seed, 49, .5, 42)
                start, end, factor, running = self.one_over_the_change(listed)
                self.assertFalse(running)
                self.assert_near(tokens, start, CHANGE)
                self.assert_near(tokens, end, 42 * 24)
                self.assertTrue(.42 <= factor <= .58, factor)

    def test_a_dearer_period_is_found(self) -> None:
        for seed in SEEDS:
            with self.subTest(seed=seed):
                for days, until, running in ((31, 10_000, True), (49, 42, False)):
                    listed, _ = changed(seed, days, 2.0, until)
                    _, _, factor, found_running = self.one_over_the_change(listed)
                    self.assertEqual(found_running, running)
                    self.assertTrue(1.7 <= factor <= 2.4, factor)


class NothingRunningTests(unittest.TestCase):
    """Histories without a change: no running finding, and none in the first 120 hours."""

    def assert_quiet(self, listed) -> None:
        self.assertEqual([f for f in listed if f[3]], [])
        self.assertEqual([f for f in listed if f[0] < 120], [])

    def test_no_change(self) -> None:
        for seed in SEEDS:
            for days in (28, 70):
                with self.subTest(seed=seed, days=days):
                    self.assert_quiet(find(*trajectory(seed, days)))

    def test_sonnet_instead_of_opus_is_no_change(self) -> None:
        for seed in SEEDS:
            with self.subTest(seed=seed):
                gains, tokens = trajectory(seed, 38, more=lambda d: 1.8 if d >= 28 else 1.0)
                self.assert_quiet(find(gains, tokens, model=lambda d: SONNET if d >= 28 else OPUS))

    def test_work_after_the_weekly_limit(self) -> None:
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assert_quiet(find(*trajectory(seed, 42), scale=100 / 45))  # 100 % after 45 points

    def test_work_after_the_full_five_hour_window(self) -> None:
        full = [(T0 + d * DAY + 10 * HOUR, 100.0, T0 + d * DAY + 20 * HOUR) for d in range(28, 35)]
        for seed in SEEDS:
            with self.subTest(seed=seed):
                gains, tokens = trajectory(seed, 35)
                for d in range(28, 35):
                    gains[d * 24 + 10:d * 24 + 20] = [0] * 10
                self.assert_quiet(find(gains, tokens, five=full))

    def test_hours_before_the_logs_were_complete(self) -> None:
        # The logs of the first 20 days are gone, their percent were measured all the same.
        for seed in SEEDS:
            with self.subTest(seed=seed):
                gains, tokens = trajectory(seed, 60, more=lambda d: 0.0 if d < 20 else 1.0)
                self.assert_quiet(find(gains, tokens, complete=T0 + 20 * DAY))


class SearchRuleTests(unittest.TestCase):
    """Each condition of the search, on hours without noise: one token an hour, percent in stretches."""

    def search(self, hours: int, *stretches, base: float = 1.0) -> list:
        percent = [base] * hours
        for start, end, rate in stretches:
            percent[start:end] = [rate] * (end - start)
        return [(a, b, round(f, 3)) for a, b, f in changes.search_all(percent, [1.0] * hours)]

    def test_a_period_lasts_a_day_at_least(self) -> None:
        self.assertEqual(self.search(400, (200, 220, 5)), [(196, 220, 4.333)])

    def test_it_needs_five_days_of_normal_time_ahead(self) -> None:
        self.assertEqual(self.search(600, (150, 250, 2)), [(150, 250, 2.0)])
        # Too early, and no later part of it comes near enough to what the whole explains.
        self.assertEqual(self.search(600, (60, 160, 2)), [])

    def test_splits_that_leave_under_five_days_outside_set_no_bar(self) -> None:
        self.assertEqual(self.search(300, (0, 30, 0), (160, 190, 4), (250, 300, 0)),
                         [(160, 190, 5.684), (246, 300, .086)])

    def test_points_needed_inside_and_outside(self) -> None:
        self.assertEqual(self.search(500, (160, 240, .02), base=.045), [])   # 1.6 points inside
        self.assertEqual(self.search(400, (260, 310, .1), base=.02), [])     # 7 points outside

    def test_the_distance_holds_against_the_time_before_alone(self) -> None:
        self.assertEqual(self.search(450, (0, 200, 1.5), (250, 350, 2)), [])

    def test_and_against_the_time_after_alone_from_two_days_on(self) -> None:
        self.assertEqual(self.search(298, (0, 150, 1.5), (150, 198, 3), (198, 298, 2)), [])
        self.assertEqual(self.search(350, (0, 150, 2.5), (160, 310, 4), (310, 350, .25)),
                         [(310, 350, .079), (160, 310, 1.662)])

    def test_dearer_since_is_read_as_dearer_not_as_cheaper_before(self) -> None:
        self.assertEqual(self.search(400, (200, 400, 2)), [(200, 400, 2.0)])

    def test_three_periods_at_most(self) -> None:
        four = [(a, a + 48, 4) for a in (200, 400, 600, 800)]
        self.assertEqual(len(self.search(1200, *four)), 3)


class HeldTests(unittest.TestCase):
    def test_a_finished_cheaper_period_stays_for_70_days_after_its_end(self) -> None:
        for seed in SEEDS:
            with self.subTest(seed=seed):
                gains, tokens = trajectory(seed, 42 + 74, lambda d: .5 if 28 <= d < 42 else 1.0)
                with mock.patch("tokentempo.changes.WINDOW_HOURS", len(gains)):
                    first, percent, used = measured(gains, tokens)
                # The whole history once, cut to what each run would see: measuring it each time costs seconds.
                percent = [None] * (first - H0) + percent
                used = [None] * (first - H0) + used
                held, seen, gone = [], None, False
                for n in range(42 * 24 + 36, len(gains), 6):
                    start = max(first, H0 + n - changes.WINDOW_HOURS)
                    listed, held = changes.update(
                        start, percent[start - H0:n], used[start - H0:n], H0 + n, held)
                    over = [(f, running) for f, running in listed
                            if f.start - H0 < 42 * 24 and CHANGE < f.end - H0]
                    seen = seen or over
                    self.assertEqual(len(seen), 1, n)
                    end = seen[0][0].end - H0
                    if n - end <= changes.WINDOW_HOURS:
                        self.assertEqual(over, seen, n)
                        self.assertFalse(over[0][1])
                    else:
                        self.assertEqual(over, [], n)
                        gone = True
                self.assertTrue(gone)


class RuleTests(unittest.TestCase):
    """What a run does with a held finding, given what the search says."""

    NOW = 10_000
    OLD = Finding(NOW - 148, NOW - 48, .5)  # ended two days ago

    def update(self, found, held, now: int = NOW):
        tokens = [1.0] * 1000  # usage up to the newest hour
        with mock.patch("tokentempo.changes.search_all",
                        return_value=[(a - (now - 1000), b - (now - 1000), f) for a, b, f in found]):
            listed, kept = changes.update(now - 1000, [1.0] * 1000, tokens, now, held)
        return [(tuple(f), running) for f, running in listed], kept

    def test_a_finished_cheaper_one_is_held_and_running_or_dearer_ones_are_only_listed(self) -> None:
        running = (self.NOW - 50, self.NOW, .5)
        dearer = (self.NOW - 700, self.NOW - 600, 2.0)
        ended = (self.NOW - 400, self.NOW - 300, .5)
        listed, held = self.update([running, dearer, ended], [])
        self.assertEqual(held, [Finding(*ended)])
        self.assertEqual(listed, [(dearer, False), (ended, False), (running, True)])

    def test_running_means_reaching_into_the_last_24_hours_of_usage(self) -> None:
        listed, _ = self.update([(self.NOW - 100, self.NOW - 24, .5)], [])
        self.assertEqual([r for _, r in listed], [True])
        listed, _ = self.update([(self.NOW - 100, self.NOW - 25, .5)], [])
        self.assertEqual([r for _, r in listed], [False])

    def test_replaced_within_seven_days_only_by_one_that_differs_enough(self) -> None:
        a, b, f = self.OLD
        for new, kept in (((a + 24, b - 24, f + .04), self.OLD), ((a + 25, b, f), Finding(a + 25, b, f)),
                          ((a, b - 25, f), Finding(a, b - 25, f)), ((a, b, f + .06), Finding(a, b, f + .06))):
            with self.subTest(new=new):
                self.assertEqual(self.update([new], [self.OLD])[1], [kept])

    def test_a_running_cheaper_one_lifts_it_a_dearer_one_never_does(self) -> None:
        a = self.OLD.start
        self.assertEqual(self.update([(a, self.NOW, .5)], [self.OLD])[1], [])
        for dearer in ((a, self.NOW, 2.0), (a - 100, self.OLD.end, 2.0)):
            with self.subTest(dearer=dearer):
                self.assertEqual(self.update([dearer], [self.OLD])[1], [self.OLD])

    def test_after_seven_days_it_is_frozen(self) -> None:
        old = Finding(self.NOW - 268, self.NOW - 168, .5)
        for found in ((old.start, self.NOW, .5), (old.start - 100, old.end, .7)):
            with self.subTest(found=found):
                listed, held = self.update([found], [old])
                self.assertEqual((listed, held), ([(tuple(old), False)], [old]))

    def test_frozen_hours_are_no_part_of_the_search(self) -> None:
        old = Finding(self.NOW - 268, self.NOW - 168, .5)
        with mock.patch("tokentempo.changes.search_all", return_value=[]) as search:
            changes.update(self.NOW - 300, [1.0] * 300, [1.0] * 300, self.NOW, [old])
        gains, tokens = search.call_args[0]
        self.assertEqual((gains[31:33], gains[131:133], tokens[100]), ([1.0, None], [None, 1.0], None))

    def test_dropped_when_its_end_is_older_than_the_window(self) -> None:
        old = Finding(self.NOW - 1800, self.NOW - 1680, .5)
        self.assertEqual(self.update([], [old])[1], [old])
        self.assertEqual(self.update([], [old], self.NOW + 1)[1], [])


class MeasuredTests(unittest.TestCase):
    RESET = T0 + WEEK
    NOW = T0 + 100 * HOUR

    def hours(self, samples, now: float = NOW, five=(), tokens=(), complete: int = T0, **own):
        first, gains, used = changes.measured_hours(samples, five, tokens, complete, now, **own)
        return ({first - H0 + i: g for i, g in enumerate(gains) if g is not None},
                {first - H0 + i: t for i, t in enumerate(used) if t is not None})

    def sample(self, hour: float, used: float, reset: int = RESET):
        return (T0 + int(hour * HOUR), used, reset)

    def test_from_the_first_measurement_to_now_also_without_a_gain(self) -> None:
        gains, used = self.hours([self.sample(10, 3.0), self.sample(12, 5.0)], now=T0 + 14 * HOUR,
                                 tokens=[(H0 + 9, OPUS, 2.0), (H0 + 11, OPUS, 5.0), (H0 + 12, "x", 7.0)])
        self.assertEqual(gains, {10: 0.0, 11: 2.0, 12: 0.0, 13: 0.0})
        self.assertEqual(used, {10: 0.0, 11: 8.0, 12: 7.0, 13: 0.0})  # Opus weighs 1.6, others 1

    def test_nothing_from_the_hour_the_week_stays_at_the_limit_and_at_no_fall(self) -> None:
        gains, _ = self.hours([self.sample(1, 0.0), self.sample(3, 100.0)], now=T0 + 10 * HOUR)
        self.assertEqual(sorted(gains), [1, 2])
        gains, _ = self.hours([self.sample(1, 5.0), self.sample(3, 2.0), self.sample(4, 4.0)], now=T0 + 6 * HOUR)
        self.assertEqual(sorted(gains), [1, 3, 4, 5])

    def test_full_five_hour_window_incomplete_logs_and_own_entries(self) -> None:
        week = [self.sample(1, 0.0)]
        five = [(T0 + int(5.5 * HOUR), 100.0, T0 + 8 * HOUR), (T0 + 2 * HOUR, 99.0, T0 + 4 * HOUR)]
        gains, _ = self.hours(week, now=T0 + 12 * HOUR, five=five, complete=T0 + 3 * HOUR,
                              excluded=[(T0 + 9 * HOUR, T0 + 10 * HOUR)])
        self.assertEqual(sorted(gains), [3, 4, 8, 10, 11])

    def test_a_lasting_own_entry_is_taken_out_of_the_percent(self) -> None:
        gains, _ = self.hours([self.sample(1, 0.0), self.sample(3, 4.0), self.sample(6, 8.0)], now=T0 + 7 * HOUR,
                              lasting=[(T0 + 4 * HOUR, 4.0)])
        self.assertEqual((gains[2], gains[5]), (4.0, 1.0))

    def test_only_the_last_ten_weeks_and_a_later_window_takes_over_its_hours(self) -> None:
        samples = [self.sample(1, 0.0), self.sample(20, 6.0)]
        gains, _ = self.hours(samples, now=T0 + WEEK + changes.WINDOW_HOURS * HOUR - 8 * HOUR)
        self.assertEqual(min(gains), 160)
        # An early reset: the next window starts while the first has days left.
        later = T0 + 50 * HOUR + WEEK
        gains, _ = self.hours(samples + [self.sample(60, 2.0, later)], now=T0 + 62 * HOUR)
        self.assertEqual(sorted(h for h in gains if h >= 45), [45, 46, 47, 48, 49, 60, 61])


class ReadTests(unittest.TestCase):
    def test_only_valid_entries_are_read(self) -> None:
        good = {"start": 3600, "end": 7200, "factor": .5, "running": False}
        bad = [{}, "x", None, dict(good, start=7200), dict(good, factor=.049), dict(good, factor=20.1),
               dict(good, factor="0.5"), dict(good, factor=True), dict(good, start=None),
               dict(good, end=float("inf")), dict(good, start=float("nan")), dict(good, running=1),
               dict(good, factor=float("nan"))]
        edges = [dict(good, factor=.05), dict(good, factor=20)]
        self.assertEqual(changes.read_detected({"detected": [good, *bad, *edges]}), [good, *edges])
        for saved in (None, [], {}, {"detected": {}}, {"detected": 3}):
            self.assertEqual(changes.read_detected(saved), [])


if __name__ == "__main__":
    unittest.main()
