# Weeks at the limit count with their demand

A measured week that stood at 100 % until its reset is continued from the hour it got there, with the same damped [blend](../../GLOSSARY.md#blend) as the running week, taken from the recent weeks that did not end at the limit. An even week to 100 % stands in when there is none. `past_weeks`, the end value, the profile, the fair pace and `k` keep the reported values, `k` counting a [stopped week](../../GLOSSARY.md#stopped-week) only up to the stop. Around an announced period these read converted values ([ADR 0029](0029-past-weeks-are-converted-by-a-shipped-list-of-periods.md)).

A week at the limit does not say that nothing more was needed. Someone who often hits the limit therefore got forecasts that were too low.

The error measure follows: 100 % is a lower bound, so a forecast above it is a hit, and no forecast is checked from an hour that already had 100 % used. Otherwise cases that always hit would flatter `accuracy` and allow upgrading too easily ([ADR 0008](0008-upgrading-to-a-stronger-model-needs-proven-accuracy.md)). `bench_version` rose to 2.

## Considered Options

The numbers come from a simulation of a history of 11 weeks.

**Leaving weeks at the limit as they are** was rejected: with twice the usage, continuing them lowered the error of later weeks by 21 to 25 %. Combined with converting earlier weeks to the rate of the running week in a usage promotion, leaving them was worse than doing neither while the promotion ran, and afterwards helped only half as much.

**Continuing undamped with the shape of the other weeks** was rejected: with twice the usage and earlier weeks converted for a promotion as well, it was a little more accurate (error of later weeks down 43 % instead of 36 %), but after an early limit about 15 % of the forecasts said "tight" wrongly, with values up to 1928 %. Capping it at the week's own pace still left 11 to 12 % wrong "tight".

**Adding only the usual rest** was rejected: after an early limit the error fell by 15 and 13 % instead of 44 and 42 %, and 18 % of the forecasts said "room" wrongly.

**Continuing only at the week's own pace** was rejected: in weeks that lay wholly within a promotion it lowered the error by 4 to 12 %, against 9 to 28 % with the undamped shape of the other weeks (preliminary test, 26 draws).

## Consequences

The continued week is not capped. After a stop at hour 20 next to quiet weeks up to 60 % it reaches 535 %. This is accepted, the forecast of the running week stays usable. A week known only from the session logs cannot be recognized as stopped.
