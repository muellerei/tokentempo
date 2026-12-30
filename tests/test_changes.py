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
                    # Every six hours until the end has settled and around the day the period is dropped. Between
                    # them its hours are out of the search and nothing about it can change: every two days will do.
                    if 51 * 24 <= n < 110 * 24 and n % 48:
                        continue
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

    def test_one_whose_report_is_switched_off_stays_as_it_is(self) -> None:
        a, b, f = self.OLD
        muted = [((b - 1) * HOUR, (b + 10) * HOUR)]
        for found in ((a, self.NOW, .5), (a - 100, b, .7)):    # would lift it, would replace it
            with self.subTest(found=found):
                with mock.patch("tokentempo.changes.search_all",
                                return_value=[(x - (self.NOW - 1000), y - (self.NOW - 1000), z) for x, y, z in [found]]):
                    listed, held = changes.update(self.NOW - 1000, [1.0] * 1000, [1.0] * 1000, self.NOW,
                                                  [self.OLD], muted=muted)
                self.assertEqual(([(tuple(k), r) for k, r in listed], held), ([(tuple(self.OLD), False)], [self.OLD]))

    def test_dropped_when_its_end_is_older_than_the_window(self) -> None:
        old = Finding(self.NOW - 1800, self.NOW - 1680, .5)
        self.assertEqual(self.update([], [old])[1], [old])
        self.assertEqual(self.update([], [old], self.NOW + 1)[1], [])


def flat(*weeks):
    """Samples and hourly tokens of weeks given as (points, million tokens) per half week, evenly spread."""
    samples, tokens = [], []
    for week, halves in enumerate(weeks):
        start = T0 + week * WEEK
        samples.append((start, 0.0, start + WEEK))  # measured from the first hour on
        total = 0.0
        for h in range(168):
            points, millions = halves[h // 84]
            total += points / 84
            samples.append((start + (h + 1) * HOUR, total, start + WEEK))
            tokens.append((H0 + week * 168 + h, OPUS, millions / 84 * 1e6))
    return samples, tokens


def found(start: int, end: int, factor: float = .5, running: bool = False) -> dict:
    """A detected period, in hours since the first one."""
    return {"start": T0 + start * HOUR, "end": T0 + end * HOUR, "factor": factor, "running": running}


def values(weeks, detected=(), before: int = 1, extra=(), five=(), samples=()):
    stored, tokens = flat(*weeks)
    now = T0 + len(weeks) * WEEK - before * HOUR
    stored = [s for s in stored if s[0] <= now] + list(samples)
    return changes.percent_values(stored, five, tokens + list(extra), T0, list(detected), now)


USUAL = ((30, 180), (30, 180))
HALF_CHANGED = ((30, 180), (15, 180))


def column(result, key):
    return [row[key] for row in result["weeks"]]


class PercentValueTests(unittest.TestCase):
    LAST = 2 * 168 + 84  # the second half of the third week

    def three(self, **kw):
        return values([USUAL, USUAL, HALF_CHANGED], [found(self.LAST, 3 * 168, running=True)], **kw)

    def test_a_week_is_split_at_a_finding(self) -> None:
        result = self.three()
        self.assertEqual(column(result, "value"), [6, 6, 6, 12])
        self.assertEqual(column(result, "changed"), [None, None, None, "more"])
        self.assertEqual(column(result, "running"), [False, False, True, True])
        self.assertEqual((result["usual"], result["now"], result["reset"]), (6, 12, T0 + 3 * WEEK))
        self.assertEqual(column(result, "opus_share"), [1, 1, 1, 1])
        self.assertEqual(column(result, "points")[:3], [60, 60, 30])
        self.assertEqual(column(result, "tokens")[:3], [360, 360, 180])

    def test_tokens_carry_no_model_weight_and_opus_share_is_of_the_tokens(self) -> None:
        extra = [(H0 + h, SONNET, 360 / 168 * 1e6) for h in range(168)]
        result = values([USUAL], extra=extra)
        self.assertEqual(column(result, "value"), [12])
        self.assertEqual(column(result, "opus_share"), [.5])

    def test_a_dearer_period_is_less(self) -> None:
        result = values([USUAL, USUAL, ((30, 180), (60, 180))], [found(self.LAST, 3 * 168, 2.0)])
        self.assertEqual(column(result, "changed")[-2:], [None, "less"])

    def test_a_week_under_ten_points_is_left_out(self) -> None:
        result = values([USUAL, ((4, 24), (5, 30)), USUAL])
        self.assertEqual([r - T0 for r in column(result, "reset")], [WEEK, 3 * WEEK])

    def test_a_split_week_under_ten_points_is_left_out_as_a_whole(self) -> None:
        for points, count in ((4, 0), (6, 2)):
            with self.subTest(points=points):
                result = values([((points, 30), (points, 30))], [found(0, 84)], before=0)
                self.assertEqual(len(result["weeks"]), count)

    def test_a_part_of_a_split_week_needs_four_points(self) -> None:
        for points, parts in ((4, ["more", None]), (3.9, [None])):
            with self.subTest(points=points):
                result = values([((points, 30), (30, 180))], [found(0, 84)], before=0)
                self.assertEqual(column(result, "changed"), parts)

    def test_eight_weeks_at_most_oldest_first(self) -> None:
        resets = column(values([USUAL] * 10), "reset")
        self.assertEqual(resets, [T0 + (k + 1) * WEEK for k in range(2, 10)])

    def test_now_needs_ten_points_without_a_running_finding(self) -> None:
        self.assertIsNone(values([USUAL, ((9, 54), (0, 0))])["now"])
        self.assertEqual(values([USUAL, ((11, 66), (0, 0))])["now"], 6)

    def test_now_comes_from_the_running_finding_from_four_points(self) -> None:
        for points, expected in ((3, None), (5, 12)):
            with self.subTest(points=points):
                result = values([USUAL, ((30, 180), (points, points * 12))],
                                [found(168 + 84, 2 * 168, running=True)])
                self.assertEqual(result["now"], expected)

    def test_an_hour_belongs_to_one_finding_running_first_then_cheaper_then_dearer(self) -> None:
        week = [((10, 60), (10, 60))]
        for detected, changed in (
                ([found(0, 168, 2.0), found(0, 168, .5)], ["more"]),
                ([found(0, 168, .5), found(0, 168, 2.0, running=True)], ["less"]),
                ([found(0, 168, 2.0), found(84, 168, .5)], ["less", "more"])):
            with self.subTest(detected=detected):
                self.assertEqual(column(values(week, detected, before=0), "changed"), changed)

    def test_parts_are_in_the_order_they_start(self) -> None:
        result = values([HALF_CHANGED], [found(0, 84)], before=0)
        self.assertEqual(column(result, "changed"), ["more", None])

    def test_the_course_has_a_point_every_three_hours_over_48_hours(self) -> None:
        result = values([USUAL] * 9, before=0)
        ends = [end for end, _ in result["course"]]
        self.assertEqual((ends[-1], ends[0]), (T0 + 9 * WEEK, T0 + WEEK))
        self.assertEqual({b - a for a, b in zip(ends, ends[1:])}, {3 * HOUR})
        self.assertEqual({v for _, v in result["course"]}, {6})

    def test_the_course_needs_four_points_in_its_48_hours(self) -> None:
        # 48 hours hold 4 points at 14 points a week, 3.4 at 12.
        self.assertIsNone(values([((6, 36), (6, 36))], before=0)["course"][-1][1])
        self.assertEqual(values([((8, 48), (8, 48))], before=0)["course"][-1][1], 6)

    def test_the_usual_range_leaves_out_what_touches_a_finding_and_needs_20_values(self) -> None:
        result = values([USUAL] * 3 + [((30, 360), (30, 360))], [found(3 * 168, 4 * 168, .5)], before=0)
        self.assertEqual(result["usual_range"], [6, 6])
        low, high = values([USUAL] * 3 + [((30, 360), (30, 360))], before=0)["usual_range"]
        self.assertEqual((low, high), (6, 12))

    def test_the_usual_range_needs_20_values(self) -> None:
        # At 60 points a week 48 hours hold four points from hour 12 on.
        for count, expected in ((19, None), (20, [6, 6])):
            with self.subTest(values=count):
                samples, tokens = flat(USUAL)
                now = T0 + (12 + 3 * (count - 1)) * HOUR
                result = changes.percent_values([s for s in samples if s[0] <= now], (), tokens, T0, [], now)
                self.assertEqual(len([v for _, v in result["course"] if v is not None]), count)
                self.assertEqual(result["usual_range"], expected)

    def test_without_a_measured_hour_there_is_nothing(self) -> None:
        self.assertEqual(changes.percent_values([], (), [], T0, [], T0 + WEEK),
                         {"reset": None, "now": None, "usual": None, "weeks": [], "course": [], "usual_range": None})

    def test_after_28_days_a_running_finding_is_the_usual(self) -> None:
        cheap = ((30, 360), (30, 360))
        # 28 days before the end of ten weeks is the start of the seventh.
        for before, usual, marked in ((6, 6, True), (5, 12, False)):
            with self.subTest(weeks_before=before):
                weeks = [USUAL] * before + [cheap] * (10 - before)
                result = values(weeks, [found(before * 168, 10 * 168, running=True)])
                self.assertEqual((result["usual"], result["now"]), (usual, 12))
                self.assertEqual("more" in column(result, "changed"), marked)
        self.assertEqual(result["usual_range"], [12, 12])


class PercentChangeTests(unittest.TestCase):
    NOW = T0 + 10 * WEEK
    BEGIN = NOW - 3 * DAY  # of the running week

    def change(self, *detected):
        return changes.percent_change(list(detected), self.BEGIN, self.NOW)

    def entry(self, start_days: float, end_days: float, factor: float = .5, running: bool = False) -> dict:
        return {"start": self.NOW - int(start_days * DAY), "end": self.NOW - int(end_days * DAY), "factor": factor,
                "running": running}

    def test_the_running_one_has_no_end(self) -> None:
        self.assertEqual(self.change(self.entry(9, 0, running=True), self.entry(30, 1, 2.0)),
                         {"from": self.NOW - 9 * DAY, "until": None, "ratio": 2.0, "phase": "running"})

    def test_else_the_last_ended_one_that_touches_the_running_week(self) -> None:
        self.assertEqual(self.change(self.entry(9, 2), self.entry(2, 1, 1.6)),
                         {"from": self.NOW - 2 * DAY, "until": self.NOW - DAY, "ratio": .625, "phase": "ended"})
        self.assertIsNone(self.change(self.entry(9, 3)))
        self.assertIsNone(self.change())

    def test_not_after_more_than_28_days_of_running(self) -> None:
        self.assertIsNotNone(self.change(self.entry(28, 0, running=True)))
        self.assertIsNone(self.change(self.entry(28.1, 0, running=True)))
        self.assertIsNotNone(self.change(self.entry(40, 1)))  # an ended one may be as long as it was


class ReadValuesTests(unittest.TestCase):
    RESET = T0 + WEEK
    ROW = {"reset": T0 + WEEK, "value": 6.0, "points": 30, "tokens": 180, "opus_share": .5, "changed": None,
           "running": True}
    SAVED = {"reset": T0 + WEEK, "now": 6.0, "usual": 5.0, "weeks": [ROW], "course": [[T0, None], [T0 + 1, 6.0]],
             "usual_range": [4.0, 7.0]}

    def test_a_good_file_is_passed_on(self) -> None:
        expected = {k: v for k, v in self.SAVED.items() if k != "reset"}
        self.assertEqual(changes.read_values(self.SAVED, self.RESET + 60), expected)

    def test_the_week_before_the_reset_is_not_now(self) -> None:
        for reset in (self.RESET + WEEK, None):
            with self.subTest(reset=reset):
                result = changes.read_values(self.SAVED, reset)
                self.assertIsNone(result["now"])
                self.assertEqual([r["running"] for r in result["weeks"]], [False])
                self.assertEqual(result["usual"], 5.0)

    def test_nothing_but_finite_and_well_shaped_values_gets_through(self) -> None:
        self.assertIsNone(changes.read_values(None, self.RESET))
        self.assertIsNone(changes.read_values([1], self.RESET))
        empty = {"now": None, "usual": None, "weeks": [], "course": [], "usual_range": None}
        self.assertEqual(changes.read_values({}, self.RESET), empty)
        for bad in (float("nan"), float("inf"), -1.0, "6", True, 10 ** 400, [], {}):
            with self.subTest(bad=bad if not isinstance(bad, int) else "int"):
                saved = {"reset": bad, "now": bad, "usual": bad, "usual_range": [bad, 7.0],
                         "weeks": [dict(self.ROW, value=bad), dict(self.ROW, reset=bad), "x",
                                   dict(self.ROW, points=bad), dict(self.ROW, tokens=bad),
                                   dict(self.ROW, changed="up")],
                         "course": [[bad, 1.0], [T0, bad], [T0], "x"]}
                self.assertEqual(changes.read_values(saved, self.RESET), empty)
                (row,) = changes.read_values(dict(self.SAVED, weeks=[dict(self.ROW, opus_share=bad)]),
                                             self.RESET)["weeks"]
                self.assertIsNone(row["opus_share"])
        for key in ("weeks", "course", "usual_range"):
            with self.subTest(key=key):
                self.assertEqual(changes.read_values({key: 5}, self.RESET), empty)
        self.assertIsNone(changes.read_values(dict(self.SAVED, usual_range=[7.0, 4.0]), self.RESET)["usual_range"])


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
               dict(good, end=float("inf")), dict(good, end=10 ** 400), dict(good, start=float("nan")), dict(good, running=1),
               dict(good, factor=float("nan"))]
        edges = [dict(good, factor=.05), dict(good, factor=20)]
        self.assertEqual(changes.read_detected({"detected": [good, *bad, *edges]}), [good, *edges])
        for saved in (None, [], {}, {"detected": {}}, {"detected": 3}):
            self.assertEqual(changes.read_detected(saved), [])


class ProjectPointsTests(unittest.TestCase):
    """The points of a week shared out over the projects, by their tokens in each part of the week."""

    FIRST = H0

    def share(self, gains, tokens, bounds=(), span=None):
        rows = [(self.FIRST + h, project, amount) for h, project, amount in tokens]
        return changes.project_points(self.FIRST, gains, rows, span or range(self.FIRST, self.FIRST + len(gains)),
                                      [self.FIRST + b for b in bounds])

    def test_each_part_of_the_week_is_shared_out_for_itself(self) -> None:
        gains = [30, 15]
        tokens = [(0, "a", 120), (0, "b", 60), (1, "a", 60), (1, "b", 120)]
        self.assertEqual(self.share(gains, tokens, bounds=[1]), {"a": 25, "b": 20})
        self.assertEqual(self.share(gains, tokens), {"a": 22.5, "b": 22.5})

    def test_under_ten_points_there_is_none(self) -> None:
        self.assertIsNone(self.share([4, 5], [(0, "a", 1)]))
        self.assertEqual(self.share([4, 6], [(0, "a", 1)]), {"a": 10})

    def test_only_measured_hours_of_the_week_count(self) -> None:
        gains = [50, 10, None, 20]
        tokens = [(0, "before", 9), (1, "a", 1), (2, "unmeasured", 9), (3, "b", 2)]
        result = self.share(gains, tokens, span=range(self.FIRST + 1, self.FIRST + 4))
        self.assertEqual(result, {"a": 10, "b": 20})

    def test_points_of_a_part_without_tokens_go_to_all_in_proportion(self) -> None:
        result = self.share([30, 15], [(0, "a", 2), (0, "b", 1)], bounds=[1])
        self.assertEqual({k: round(v, 9) for k, v in result.items()}, {"a": 30, "b": 15})

    def test_points_without_any_tokens_are_given_to_nobody(self) -> None:
        self.assertIsNone(self.share([30, 15], []))


if __name__ == "__main__":
    unittest.main()
