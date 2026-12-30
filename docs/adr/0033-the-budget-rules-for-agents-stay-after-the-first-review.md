# The budget rules for agents stay as they are after the first review

Since 2026-12-01 the budget steers subagents in two places. The [guard](../../GLOSSARY.md#guard) gives a hint or asks at a start, and the agent that hands out tasks takes the second value of a [latitude](../../GLOSSARY.md#latitude) only when the budget allows it. Four weeks later both criteria set for the review are met, and the rules stay unchanged. The data do not show that the steering caused the result, so the guard is judged again after the next week that gets tight.

## Measured

One user's usage in all projects, as shares of all [weighted tokens](../../GLOSSARY.md#weighted-tokens). The [baseline](../../GLOSSARY.md#baseline) covers the 14 days up to 2026-11-30, the comparison the 14 days up to 2026-12-30.

| | Baseline | Now | Criterion |
|---|---|---|---|
| Opus in subagents | 9.9 % | 1.4 % | not higher than the baseline |
| Sonnet in subagents | 31.6 % | 40.3 % | |
| Opus in the main session | 44.2 % | 49.3 % | |
| Tasks with a latitude for the model, among those since 2026-12-01 that name a model | | 8 of 271 (3.0 %) | at most 25 % |

What the drop of Opus in subagents comes from:

- **A different mix of projects, about half of it.** One project made up 46 % of the usage in the baseline and 7 % now, and nearly all Opus subagents of the baseline ran there. With the old mix the share would now be 5.9 %.
- **Less Opus within that project,** 20.4 % of its usage before and 12.0 % now. Most of this is the role that builds tasks, down from 9.7 % to 2.0 %. A rule that does not depend on the budget fits this: a task that asks for a stronger model has to say why. That it is the cause is not proven.

What the steering itself did since 2026-12-01:

- **The guard** saw 1423 starts. It did nothing at 1129, gave a hint at 287 and asked at 7, all for Opus on 2026-12-10 and 2026-12-11. All 7 agents then ran on Opus.
- **The week was rarely tight.** In the 14 days of the comparison the level was `room` at 714 of 733 starts, so the guard had little to do.
- **The second value of a latitude** was taken in none of the 5 recorded cases, because `upgrade_allowed` was false each time. The [accuracy](../../GLOSSARY.md#accuracy) was still `null`: it needs at least 5 measured weeks, and there were 4 ([ADR 0008](0008-upgrading-to-a-stronger-model-needs-proven-accuracy.md)).

## Considered Options

**Tightening the rules now** was rejected: both criteria are met, and there is no measured problem that a stricter rule would solve.

**Removing the guard because every question ended in a start** was rejected: 7 questions on two days are too few to judge it. A question leaves the decision with the person ([ADR 0007](0007-the-guard-asks-never-denies-and-fails-open.md)), so a yes is a valid answer.

**Waiting with the record until a tight week has been measured** was rejected: nobody knows when that week comes, and the guard log keeps only 35 days.

## Consequences

The falling share must not be cited as proof that the steering works. The next review of the guard needs a week at `ease` and looks at how often a question changed the start. The use of the second value can only be judged once accuracy exists. The baseline is the only record from before the steering and must not be overwritten.

All figures rest on one user's usage, and the comparison includes the Christmas holidays.
