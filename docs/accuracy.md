# How well the forecast hits: nine real weeks

A case study on one user's data, as of December 2026 (core 0.3.1): nine weeks, three of them [measured](../GLOSSARY.md#measured-week) through the statusline and six rebuilt from the session logs ([log weeks](../GLOSSARY.md#log-week)). That is a small sample. The numbers show how the forecast behaves; they are no promise for your weeks. All nine weeks ended before the first [announced period](../GLOSSARY.md#announced-period) and no measured week reached the limit, so the numbers still hold with the later handling of both. Your own numbers: `tokentempo benchmark` (see [below](#check-your-own-weeks)).

## How it was measured

- Every hour of every week was replayed the way the [benchmark](../GLOSSARY.md#benchmark) does it: the forecast at hour `h` sees only the data up to hour `h`, never the rest of the week.
- The error is the distance between the forecast and the actual week end, in percent of that end. A week that ended at 80 % and was forecast at 88 % has an error of 10 %.
- The comparison is the straight-line estimate, the one you would do in your head: usage so far divided by the time passed, times the whole week (the candidate `linear` of the benchmark).
- Days count from the reset: day 1 is the first 24 hours. Weekdays are left out on purpose, because every subscription resets at its own time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/accuracy-dark.svg">
  <img src="images/accuracy-light.svg" alt="Mean error of the week forecast by hour since the reset: tokentempo and the straight-line estimate both start high, tokentempo stays below the straight line from about hour 6 to day 6, and both meet at about 6 % on day 7" width="820">
</picture>

The axis is cut at 100 %: one week was off by more than that on day 1, and the straight-line estimate was off by 122 % in the first hour.

## By day

| Day after the reset | tokentempo | straight line | weeks where tokentempo was closer | weeks within 10 % (tokentempo / straight line) |
|---|---|---|---|---|
| 1 | 46 % | 62 % | 6 of 8 | 0 / 0 of 8 |
| 2 | 33 % | 43 % | 6 of 8 | 1 / 1 of 8 |
| 3 | 16 % | 26 % | 6 of 8 | 2 / 0 of 8 |
| 4 | 9 % | 17 % | 6 of 9 | 5 / 4 of 9 |
| 5 | 11 % | 22 % | 7 of 9 | 5 / 1 of 9 |
| 6 | 10 % | 14 % | 5 of 9 | 5 / 3 of 9 |
| 7 | 7 % | 6 % | 4 of 9 | 8 / 8 of 9 |

Mean error over all forecasts made on that day. Day 1 to 3 count eight weeks: one measured week started mid-week, so its first days are missing.

## What this means

- **Days 1 and 2: a direction, not a number.** The forecast is off by a third to a half. It beats the straight line in most weeks, but neither is reliable. This early the forecast mostly says "a usual week"; whether the week turns out busy or quiet shows only later.
- **Day 3: usable.** About 16 % off, against 26 % for the straight line.
- **From day 4: reliable to about 10 %.** The mean error stays between 9 and 11 %, and in five of nine weeks the forecast was within 10 % of the end. The straight line is off by 14 to 22 % on these days, so the forecast roughly halves its error. These days still leave time to change course.
- **Day 7: no advantage left.** With a day to go, both land about 6 % off.

Over days 1 to 6 the forecast was closer than the straight line in about two of three weeks. The likely reason is the weekly rhythm: a quiet night or weekend pulls it down, a busy morning pushes it up. The forecast knows the rhythm from the past weeks and does not follow every swing.

## Where it misses

- **Quiet weeks come out too high, busy weeks too low.** The [blend](../GLOSSARY.md#blend) scales the typical rest of the week by the square root of how this week runs against a typical one, so it pulls every week part of the way back to the usual. In one week, 18 hours after the reset, usage was almost exactly where a usual week stands at that hour. The forecast said a usual week; the week then went quiet and ended at 40 % of a usual one, an error of 138 %. Nothing in the data up to that hour could have shown it. That single week causes the bump of the mean curve on day 1: without it, the mean error falls from hour 15 to hour 18 (40 % to 38 %) instead of rising (38 % to 51 %).
- **The second half of the week comes out a little low.** On days 5 to 7 the forecast was below the actual end on 21 of 27 days (nine weeks, three days each), by 4 % of the week end on average. The cause is not established; one candidate is that usage grew from week to week, which the past weeks cannot show yet.
- **The upper edge of the [band](../GLOSSARY.md#band) is no bound.** It is the forecast plus the mean error. On the three measured weeks, of 68 forecasts for the week end (one every 6 hours, with the band computed as the benchmark does), the week ended above the upper edge in 20, about three in ten; 18 of them fall in one busy week. The sentence under the bar therefore says "about 95 % if the week runs high" and does not call it the worst case.

## The weight of the blend

The blend weight β is fixed at 0.5 ([ADR 0004](adr/0004-the-week-end-is-forecast-from-a-blend.md)). Replayed with other weights on the same weeks, 0.5 had the lowest mean error over the week:

| β | 0.3 | 0.5 | 0.6 | 0.7 | 0.8 | 1.0 (share) |
|---|---|---|---|---|---|---|
| mean error | 18.9 % | 14.5 % | 16.2 % | 18.5 % | 21.2 % | 26.6 % |

## Short distances

From any measured hour to a later one in the same week, the error grows with the distance: ±2.7 points of the limit one day ahead, ±5.4 points three days ahead, ±11.4 points a week ahead. These are points of the limit, not percent of the week end.

## Check your own weeks

`tokentempo benchmark` replays the same rules on your weeks once a day and shows the table; `tokentempo benchmark --json` gives the numbers ([format](cli.md#benchmark-how-well-would-each-rule-have-hit)). Its days count whole days since the reset, so its "Day 1" is day 2 in this page. Method and terms: [forecast.md](forecast.md#benchmark-how-well-would-each-rule-have-hit).
