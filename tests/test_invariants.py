"""Rules of the weekly forecast and the bench that must hold for any input, checked on generated cases."""

from __future__ import annotations

import json
import math
import random
import unittest

from helpers import WEEK, shaped_week  # noqa: F401  (also puts src/ on the path)

from tokentempo import pruefstand
from tokentempo.app import _forecast_dict
from tokentempo.forecast import EARLY_ELAPSED_PCT, WEEK_HOURS, forecast_week
from tokentempo.model import Window

SEED = 20261206
CASES = 400
BENCH_CASES = 15   # the bench replays every week at many start hours, far slower per case
BASE_RESET = 1_800_000_000 - 1_800_000_000 % 3600

BROKEN_BENCH_ENTRIES = (
    {"n": float("inf"), "e": 3.0}, {"n": 10 ** 400, "e": 3.0}, {"n": 5, "e": 1e308},
    {"n": 5, "e": -5}, {"n": 5, "e": float("nan")}, {"n": -3, "e": 2.0}, {"n": "x", "e": 2.0},
    {"e": 2.0}, {"n": 4}, None, 7,
)


def hourly_samples(resets_at, values_by_hour):
    start = resets_at - WEEK
    return [(start + h * 3600, v, resets_at) for h, v in values_by_hour]


def early_reset_week(rng, resets_at):
    """Climbs, then drops by 10 points or more inside the same window and climbs again."""
    end = rng.uniform(40, 100)
    cut = rng.randint(30, 140)
    peak = end * cut / 168
    drop = rng.uniform(10, max(10.0, peak))
    values = []
    for h in range(1, 169):
        if h <= cut:
            values.append((h, end * h / 168))
        else:
            values.append((h, max(0.0, peak - drop) + (h - cut) * rng.uniform(0.05, 0.3)))
    return hourly_samples(resets_at, values)


def dented_week(rng, resets_at):
    """Smooth week with single hours 1 point low that recover on the next sample."""
    end = rng.uniform(10, 100)
    values = [(h, end * (h / 168) ** 1.2) for h in range(1, 169)]
    for _ in range(rng.randint(1, 6)):
        i = rng.randrange(1, len(values) - 1)
        values[i] = (values[i][0], max(0.0, values[i][1] - 1.0))
    return hourly_samples(resets_at, values)


def late_start_week(rng, resets_at):
    end = rng.uniform(20, 100)
    first = rng.randint(24, 120)
    values = [(h, end * (h / 168)) for h in range(first, 169)]
    return hourly_samples(resets_at, values)


def past_week(rng, resets_at):
    kind = rng.choice(("smooth", "early_reset", "dent", "late", "zero", "single"))
    if kind == "smooth":
        return shaped_week(resets_at, rng.uniform(5, 100), rng.choice((0.7, 1.0, 1.5, 2.0)))
    if kind == "early_reset":
        return early_reset_week(rng, resets_at)
    if kind == "dent":
        return dented_week(rng, resets_at)
    if kind == "late":
        return late_start_week(rng, resets_at)
    if kind == "zero":
        return shaped_week(resets_at, 0.0)
    return hourly_samples(resets_at, [(rng.randint(1, 168), rng.uniform(0, 100))])


def current_week(rng, resets_at, now):
    """Samples of the running window up to `now`, and its current value."""
    start = resets_at - WEEK
    now_h = (now - start) / 3600
    kind = rng.choice(("smooth", "dent", "late", "zero", "single"))
    end = rng.uniform(5, 100)
    last = max(1, int(now_h))
    if kind == "zero":
        values = [(h, 0.0) for h in range(1, last + 1)]
    elif kind == "single":
        values = [(last, end * last / 168)]
    elif kind == "late":
        first = min(last, rng.randint(12, 100))
        values = [(h, end * h / 168) for h in range(first, last + 1)]
    else:
        values = [(h, end * (h / 168) ** rng.choice((0.8, 1.0, 1.4))) for h in range(1, last + 1)]
        if kind == "dent" and len(values) > 2:
            i = rng.randrange(1, len(values) - 1)
            values[i] = (values[i][0], max(0.0, values[i][1] - 1.0))
    samples = hourly_samples(resets_at, values)
    used = samples[-1][1] if samples else 0.0
    return samples, used


def make_log_hours(rng, weeks, first_reset):
    kind = rng.choice((None, "fitting", "no_values", "short"))
    if kind is None:
        return None
    if kind == "no_values":
        return {"start_hour": (first_reset - weeks * WEEK) // 3600}
    span = (weeks + 1) * 168
    if kind == "short":
        span //= 3
    values = [rng.choice((0.0, 0.0, rng.uniform(0, 50))) for _ in range(span)]
    return {"start_hour": (first_reset - weeks * WEEK) // 3600, "values": values}


def make_bench(rng):
    kind = rng.choice(("none", "valid", "broken", "list", "missing_key"))
    valid = {str(d): {"n": rng.randint(0, 40), "e": rng.uniform(0, 30)} for d in range(1, 8)}
    if kind == "none":
        return None
    if kind == "valid":
        return {"by_distance": valid}
    if kind == "list":
        return {"by_distance": list(valid.values())}
    if kind == "missing_key":
        return {"other": 1}
    for day in rng.sample(sorted(valid), rng.randint(1, 7)):
        valid[day] = rng.choice(BROKEN_BENCH_ENTRIES)
    return {"by_distance": valid}


def make_case(seed, number):
    rng = random.Random(seed * 1000 + number)
    weeks = rng.randint(0, 6)
    reset = BASE_RESET + WEEK * rng.randint(0, 3)
    samples = []
    for k in range(1, weeks + 1):
        samples += past_week(rng, reset - k * WEEK)
    # `now` before the early threshold, on hour boundaries and between them.
    early_h = EARLY_ELAPSED_PCT / 100 * WEEK_HOURS
    now_h = rng.choice((rng.uniform(0.5, early_h), early_h, rng.uniform(early_h, 168), rng.uniform(1, 168)))
    now = reset - WEEK + int(now_h * 3600)
    current, used = current_week(rng, reset, now)
    samples += current
    window = Window("seven_day", used, reset)
    return {"window": window, "samples": samples, "now": now,
            "log_hours": make_log_hours(rng, weeks, reset - WEEK), "bench": make_bench(rng)}


def assert_finite(test, value, path="result"):
    """Walk the serialized forecast; any float must be finite."""
    if isinstance(value, float):
        test.assertTrue(math.isfinite(value), "%s is not finite: %r" % (path, value))
    elif isinstance(value, dict):
        for key, item in value.items():
            assert_finite(test, item, "%s.%s" % (path, key))
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            assert_finite(test, item, "%s[%d]" % (path, i))


class ForecastInvariants(unittest.TestCase):
    def test_rules_hold_for_generated_weeks(self):
        for number in range(CASES):
            case = make_case(SEED, number)
            label = "seed %d case %d (used %.2f, now %d)" % (SEED, number, case["window"].used_pct, case["now"])
            with self.subTest(label):
                fc = forecast_week(case["window"], case["samples"], case["now"], case["log_hours"], case["bench"])
                self.assertGreaterEqual(fc.point, fc.used - 1e-9, "point under used")
                if fc.low is not None and fc.high is not None:
                    self.assertLessEqual(fc.low, fc.point + 1e-9, "low above point")
                    self.assertLessEqual(fc.point, fc.high + 1e-9, "point above high")
                window = case["window"]
                data = _forecast_dict(fc, window.resets_at, window.starts_at)
                assert_finite(self, data)
                json.dumps(data, allow_nan=False)


class BenchInvariants(unittest.TestCase):
    def test_rules_hold_for_generated_weeks(self):
        for number in range(BENCH_CASES):
            case = make_case(SEED + 1, number)
            with self.subTest("seed %d case %d" % (SEED + 1, number)):
                result = pruefstand.run(case["samples"], case["log_hours"], case["now"])
                json.dumps(result, allow_nan=False)
                for day, entry in result["by_distance"].items():
                    self.assertGreaterEqual(entry["e"], 0, "e of day %s" % day)
                    self.assertGreaterEqual(entry["n"], 0, "n of day %s" % day)


if __name__ == "__main__":
    unittest.main()
