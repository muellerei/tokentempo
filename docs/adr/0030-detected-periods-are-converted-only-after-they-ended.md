# Detected periods are converted only after they ended

A [detected period](../../GLOSSARY.md#detected-period) in which a percent brought more is converted like an announced one ([ADR 0029](0029-past-weeks-are-converted-by-a-shipped-list-of-periods.md)) once it has ended: in the forecast, the figures in the normal tariff and the benchmark. A running one and a dearer one are only shown. Where the shipped list covers the same hours it goes first, and an edge of less than 24 hours beyond it is left out.

ADR 0029 rejected converting on its own as soon as tokens and percent drift apart, because the cause is unknown and normal weeks vary by 17 %. Three things are different now. There is a search that only reports spans beyond a factor of 1.5 that hold against the time before and after them. It runs on tokens per percent, not on the size of a week, so a quiet week alone is no find. And the replay below shows that the cause does not matter for the forecast, which predicts percent and not the plan: converting a finished cheaper span helped even where it stood for a pause on claude.ai, and spans found by chance left the error unchanged.

## Measured

Replay on one user's hourly usage with periods and a fourfold larger plan simulated into it, daily noise of 13 %. Mean error of the forecast in points. A never converts, B converts at once up to now, C only after the end, D at once and keeps applying it, E is C and behaves like D from 14 days on, F is the mean of A and B while the period runs.

| Situation | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| Half rate: while it runs | 11.2 | 11.4 | **11.2** | 12.2 | 11.2 | 10.8 |
| Half rate: week of the end and after | 12.0 | 8.6 | **10.4** | 11.1 | 10.9 | 9.5 |
| Half rate: later weeks | 9.2 | 7.7 | **7.7** | 7.7 | 7.7 | 7.7 |
| Larger plan: week of the change | 7.8 | 10.0 | **8.0** | 5.9 | 8.0 | 9.0 |
| Larger plan: first full week | 5.5 | 15.9 | **5.7** | 5.2 | 5.7 | 10.4 |
| Larger plan: second | 5.4 | 17.9 | **5.4** | 5.7 | 5.8 | 11.0 |
| Larger plan: from the third on | 5.0 | 25.8 | **5.0** | 5.4 | 5.4 | 14.2 |

Repeated with the search as built (both directions, up to three finds, a window of ten weeks, finished ones kept), without and with 17 % noise per week:

| Situation | A | B | C |
|---|---|---|---|
| Half rate: while it runs | 8.8 / 9.9 | 10.7 / 12.5 | 8.9 / 9.9 |
| Half rate: week of the end | 9.0 / 10.4 | 5.4 / 6.8 | 7.0 / 8.2 |
| Half rate: later weeks | 11.3 / 10.6 | 9.5 / 8.7 | 9.6 / 8.7 |
| Larger plan: from the first full week | 3.7 to 4.6 | 12.7 to 20.8 | 3.7 to 5.0 |
| Pause on claude.ai: after it | 7.2 to 12.7 | 5.5 to 9.6 | 5.5 to 10.9 |
| Nothing changes | 4.2 to 10.4 | 4.1 to 11.2 | 4.1 to 10.4 |

C is never noticeably worse than not converting and in the later weeks about as good as converting at once.

## Considered Options

**Converting at once** (B) wins in the week a promotion ends, by about 1.5 points, and after a pause on claude.ai, but is three to five times as far off for weeks after a change to a larger plan.

**Converting at once and keeping it, or doing so from 14 days on** (D, E) was worse during a promotion and after it.

**The mean of both while a period runs** (F) still carries half of the error of B after a change of plan.

**Never converting** (A) leaves the forecast too low after a promotion until its weeks drop out.

**Converting dearer periods too** was rejected: after two weeks of heavy use on claude.ai the error was 7.1 instead of 5.2 points.

**Taking the end as known after 12 hours instead of 24** gains 0.3 to 0.6 points in the week of the end and loses as much after a change of plan.

## Consequences

The forecast can change once when a period ends, and again if a finished result is corrected within its first seven days. The bands come from a benchmark that is valid for one list of periods, so the collector computes it again after such a change. A chance find is converted too. A real second change next to an announced period that is shorter than 24 hours is not converted. All figures rest on one user's usage, and the change of plan is simulated.
