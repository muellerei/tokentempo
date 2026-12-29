# Forecast

## Terms

The terms used here (used, fair pace, forecast, factor, blend, share, amount, band and more) are defined once, in the [glossary](../GLOSSARY.md). The factor is `(100 − used) / (forecast − used)`; the forecast is a blend of the amount that still came in earlier weeks and the share you have reached so far (section "Forecast: blend of amount and share").

## Direction

| Symbol | Word | Condition |
|---|---|---|
| ↗ | room to spare | factor ≥ 1.25 |
| → | on pace | 1 ≤ factor < 1.25 |
| ↘ | ease off | factor < 1 |
| ■ | limit reached | used ≥ 100 % |
| … | [too early](../GLOSSARY.md#early) | neither the blend nor the share value gives a number yet (the share value steps in from 10 % of the time) |

## How the forecast gets better with every week

The forecast rests on two sources that answer different questions:

- **Claude Code history** (session logs of the last weeks): shows **when** in the week you work, for example
  "little on Mondays, a lot on Wednesdays". But it measures activity, not the limit state. Model mix, usage in claude.ai
  and in the desktop app are missing from it. That is why each of these weeks counts only half.
- **Observed week:** a week that tokentempo measured itself from start to end. It shows **how much of the limit**
  your work actually costs, and counts in full. It replaces the week from the history for the same
  period: The knowledge does not just grow, it gets more exact.

A week is a [measured week](../GLOSSARY.md#measured-week) and counts as fully observed if the measurement began at most 48 hours after the start of the week or at at most
10 % usage. If tokentempo starts in the middle of a week, the beginning of that week is missing. Such a week counts with
the part it measured, and its final value is its last measurement:

- **Rhythm:** it contributes from the hour of its first measurement, with the share of those hours as its weight (a
  week that begins at hour 120 counts about 0.29). For the hours before that its own Claude Code curve applies
  at half weight, if there is one, otherwise nothing.
- **Usual at this time:** the [typical level](../GLOSSARY.md#typical-level), the same quantity `S̄` that the blend computes with (section below).
- **Blend:** every earlier week, measured or estimated, enters with its height per hour. For a late-started week
  the first measured value times the log share of those hours applies before the measurement began, without a log the share
  of the profile. A week the limit stopped goes on beyond the stop (section "Weeks at the limit").
- **[Accuracy](../GLOSSARY.md#accuracy) (`accuracy`):** each week is checked only at mid-week, only if it measured that hour, against its
  final value and with the heights and the `k` of the weeks before it. Exception: a week already at 100 % at
  mid-week is not checked, and for a week that ended at 100 % any forecast above 100 % counts as a hit. It is
  measured in the normal tariff (section "Figures in the normal tariff").

Only `weeks_of_history` still counts the fully observed weeks alone. The percentage of confidence is internal
and appears nowhere. What the display shows from when, counted in weeks that measured the respective hour:

| Weeks with measurement | What appears |
|---|---|
| 0 | rhythm from the Claude Code history only; band from table B (measured on log weeks, not on your measurements) |
| 1 | "Usual at this time" as soon as there are earlier weeks; the week shapes the rhythm, and `k` comes from its measured hours |
| from the first measured day | the band learns daily from your measurements (benchmark, see below), without a minimum number of weeks |
| 5 | accuracy `accuracy` as soon as three of these weeks can be checked (measured at mid-week); stage 3. It controls upgrading for agents and does not appear in the display |
| 8 | no week from the history any more, only real weeks |

The bigger gain is in the first weeks: The band gets narrower with every measured day where your weeks
are regular, and `k` pins earlier weeks down instead of letting them drift with the current week. The formulas
for this are in the next sections.

## Fair pace and learning

The weekly profile (see the [glossary](../GLOSSARY.md)) is a weighted mean of cumulative share curves (share of the weekly usage up to hour h):

| Building block | Weight |
|---|---|
| even pace (prior) | 1.0 |
| week from the Claude Code history (up to 8) | 0.5 each |
| self-observed week | 1.0 each |
| week begun mid-week (measurement began in the middle of the week) | 1.0 per measured hour, 0.5 per hour with its own Claude Code curve before |

The profile is averaged per hour over the curves that know that hour. Because the hours are averaged over different
weeks with different weekly amounts, the mean can fall in places. It is therefore made monotone afterwards
(running maximum) and set to exactly 1 at hour 168: Usage never falls, and every
week ends at its own total.

- Every new week shifts the profile a little: The forecast gets better **continuously**, without fixed stages.
- **[Confidence](../GLOSSARY.md#confidence)** (`confidence`) = evidence / (evidence + 2), evidence = sum of the weights without the prior. It controls the budget decision (`decision_allowed`), does not enter the width of the band and is not displayed: The number is an amount of material, not a hit probability (`measured_days` and `log_weeks` stay in the JSON, see [cli.md](cli.md)).
- **Profile share:** `used / profile share(now)` is the [share](../GLOSSARY.md#share) value. It stays as a fallback and as the lower anchor of the upper band edge (next section).

## Forecast: blend of amount and share

The share alone concludes from a quiet start of the week that the week will be quiet, and from a strong one that it
will be strong. The amount alone (usage plus the rest that still came in earlier weeks) ignores how this week runs.
The blend combines both:

`end value = used + R̄ · (used / S̄)^β`

`S̄` is the mean state of earlier weeks at the current hour, `R̄` their mean rest until the week end, both
in percent from the heights per hour (at most the last 10 weeks, measured and estimated). `β = 0` is the
amount, `β = 1` almost the share. β is fixed at 0.5: On ten log weeks the blend with 0.5 had a 15.9 % mean
error, the share 27.2 % and the amount 52.0 %; chosen on a rolling basis, β lay between 0.10
and 0.25 in the first weeks (see [ADR 0004](adr/0004-the-week-end-is-forecast-from-a-blend.md)). The benchmark reports only if another β
clearly hits better; it never changes the computation.

The blend divides by `S̄`, but has a floor for it: The divisor is `max(S̄, 3 % of the mean end value)`.
A very small `S̄` (a quiet hour of few weeks) is almost random and would lever the point; with the floor
one point of usage shifts the forecast by about 10 instead of 33 points (measured on a real week). The forecast
is then rough and its band wide, but it does not jump. If `S̄` is below the floor and nothing has been used yet,
there is no value (the formula would give 0 and "room to spare" without end); from the first usage of the week there is one. Without earlier
weeks or with a mean end value of 0 the blend does not apply.

Order: blend, otherwise linear (used ÷ elapsed hours × 168). The share value (`used / profile share`)
is the point only if there are no comparable earlier weeks (no weeks or all with an end value of 0, for example
without `k`), and even then it applies only from 10 % of the week's time and with at least 3 % profile share: The profile contains an
even lead-in and reaches 3 % early, and dividing by such a small share jumps. With comparable
weeks the share value never steps in as the point, not even if the blend has no value (then `early`). The
5-hour window has no earlier windows and waits 10 % of the time. Direction, factor, limit time, reserve and
bar compute from `point`; the caution upwards sits in the band alone.

The curve runs from `used` to `point` along the shape of the profile.

## Weeks at the limit

A week that stood at 100 % until its reset (a [stopped week](../GLOSSARY.md#stopped-week)) says what was used up to
the stop, not what would have been used after it. Read as it is, it claims that nothing more was needed, and someone
who often hits the limit gets a forecast that is too low. So the heights of such a week go on after the stop with the
same damped computation as the running week:

`height(h) = blend(height(stop), other weeks, stop, target hour h)`

- **Other weeks** are the last 10 of the same list that did not end at the limit and ended above 0, log weeks
  included. Without one, an even week that reaches 100 % at its end stands in, spread over its hours by the tariff of
  the running week (section "Announced periods").
- **Damping and floor** of the blend apply. The pace up to the stop is the same for every hour after it, so it is
  computed once per week.
- **No cap:** After an early limit the continued week can reach several hundred percent (a stop at hour 20 next to
  quiet weeks up to 60 %: 535 %). The forecast of the running week stays usable.
- **Unchanged by this rule:** `past_weeks`, the end value, the profile, the fair pace and `k` do not see the
  continuation. `k` counts a stopped week only up to the stop, because activity after it brought no percent. The
  forecast reads the stop from the reported 100 %, never from a converted value. The figures that are measured in the
  normal tariff also stop a week that goes beyond 100 % there (section "Figures in the normal tariff").
- **Known limit:** A [log week](../GLOSSARY.md#log-week) that reached the limit cannot be recognized, it stays as it
  is.

Why this computation and not another is in [ADR 0028](adr/0028-weeks-at-the-limit-count-with-their-demand.md).

## Announced periods

Anthropic sometimes announces that usage counts differently for a while, for example at half rate over the holidays.
tokentempo ships a list of these [announced periods](../GLOSSARY.md#announced-period), each with its start, end and
factor. The tariff of an hour is the factor of the period that holds it, otherwise 1. A week at half rate looks like a
quiet week, so read as reported it makes the forecast too low once the period is over, and earlier normal weeks make it
too high while the period runs.

Before the forecast reads the past, every earlier week is converted to the tariff of the running week, hour by hour:

`gain'(h) = gain(h) / tariff(own week, h) · tariff(running week, h)`

`activity'(h) = tokens(h) · tariff(running week, h)`

- **Known end:** The running week's tariff includes its remaining hours. A period that ends on Thursday already counts
  on Monday.
- **First value:** The first value of a week holds all hours before it, measured or not. It is converted by the log
  activity of those hours. Without logs that cover all of them, every hour counts the same.
- **Fall:** Where a week falls (a reset in mid-week), the converted value falls in the same proportion, and 0 stays 0.
- **`k`** is read from the converted log series, so it stays the percent per activity at the normal rate. Weeks known
  only from the logs get the running week's tariff from the same series.
- **Unchanged:** A week whose hours all have the same tariff as the running week's passes as it is. Without a period in
  sight the forecast is bit for bit the same.
- **Shown as it was:** `used` and `past_weeks` are what Claude reported. `estimated_weeks` weighs every hour with its
  own tariff. `--reserve-like` uses the tariff that holds now.
- **Known weakness:** While a period runs and usage is very high, the forecast can miss by up to 2 points more than
  without the conversion, as long as weeks known only from the logs count. A log week cannot be recognized as stopped at the
  limit.

`json` and `budget --json` report what is in effect: `week.metering` holds the tariff of the running hour, the periods
that touch the running week with their phase and how many measured weeks were converted
([fields](cli.md#week-and-five-fields-of-the-forecast)).

`tokentempo config announced_periods off` switches all periods off, for example when one does not apply to your
account: everything then computes as with an empty list ([settings](settings.md#in-the-core-tokentempo-config-key-value)).

Why the weeks are converted this way is in [ADR 0029](adr/0029-past-weeks-are-converted-by-a-shipped-list-of-periods.md).

### Figures in the normal tariff

The forecast uses the tariff of the running week. The figures that say how good it is, and those that compare your
own hours with each other, use the normal tariff. Otherwise they would change just because a period ran. One point of
error is then always one point at the normal rate, so the limit `agent_max_accuracy_error` and figures from different
months stay comparable.

- **Accuracy and benchmark:** every week, the running one too, is converted once to the normal tariff and the log
  series is read without any tariff. Then they compute as before. All periods of the list count, also for weeks
  before tokentempo knew them, because the figures measure the method, not whether an update arrived in time.
- **A week beyond 100 %** in the normal tariff would have stopped there: every hour above is held at 100, and the
  [stopped week](../GLOSSARY.md#stopped-week) begins at the hour from which it stays there to its end. The forecast
  itself does not cap, because it needs the demand beyond 100 %.
- **A week that stopped below 100 %** in the normal tariff (usage counted more than normal) is only a lower bound, as
  100 % is: a forecast above it counts as a hit, and nothing is checked from the hours after the stop.
- **Jumps** count only hours in the normal tariff (section "Benchmark"), they are not converted.
- **Rhythm from measurements:** every increase is divided by the tariff of the hour it happened in, otherwise the
  hours of a period at half rate would look half as busy. The rhythm from the session logs counts tokens and needs
  nothing.
- **Pace of the last 24 hours:** `pace_ratio` is the usage of the last 24 hours divided by the mean per 24 hours of
  this week, both in the normal tariff and not capped ([field](cli.md#week-and-five-fields-of-the-forecast)). Without it, the same work after the end of a period at half rate
  looks faster than the week's average. There is none in the first 24 hours of a week or without usage.
  `pace_24h`, `pace_avg_24h` and `daily_budget` stay the points Claude reported.

## Detected periods

Usage can count differently without anyone announcing it. After every collection tokentempo therefore searches the
last ten weeks for [detected periods](../GLOSSARY.md#detected-period): spans in which one percent of the week limit
brought clearly more or clearly fewer tokens than in the rest of the time. It says what was measured, never why.
The result is stored and named in `json`, `budget --json` and `budget_status` as
[`percent_change`](cli.md#percent-change), together with [how many tokens a percent brought](cli.md#tokens-per-point)
(`json` only). The forecast reads it only after a period has ended
([converting](#converting-a-finished-detected-period)).

**What goes in,** hour by hour: the percent gained according to your own measurements, and the tokens from the
[usage per hour](privacy.md#usage-per-hour), Opus and Fable weighted 1.6, all other models 1. The weight is an
assumption: measured on one user's data over 26 days, one point brought 5.3 million tokens with Opus and 9.4 million
with Sonnet and Haiku, and between 1.4 and 2.2 the search gives the same result. An hour counts from the first
measurement of its week to the end of the week or now, also with no gain, because percent come in whole steps. Left
out are:

- tokens used in fast mode: a subscription pays it from credits only, so it costs no percent
- hours before all logs were still there
- hours before the first measurement of a week, and from the hour on at which the week stayed at the limit
- hours in which the 5-hour window was full, since further work then runs on credits
- a fall of the percent within a week

The [announced periods](#announced-periods) do not go in. Your [own entries](#own-entries) do: the hours of an entry
with an end, also one that only switches the report off, are left out, and lasting changes are taken out of the percent
first. A detected period that overlaps a span you switched off is not reported.

**The search** takes the span that best splits the hours into inside and outside, by
`P_in² / T_in + P_out² / T_out - P² / T` (P percent, T tokens). Its factor is `(P_in / T_in) / (P_out / T_out)`; below
1 a percent brought more.

- First only spans with a factor below 1/1.5, and only without one, spans above 1.5.
- A span holds at least 24 hours and 4 points, leaves at least 120 hours and 10 points outside, has 120 hours before
  it, explains at least 80 % of what the best split of either kind explains, and keeps the distance against the time
  before alone and, from 48 hours on, against the time after alone.
- Its hours are taken out and the search runs again, at most three times.
- It is running while it reaches into the last 24 hours before the newest hour with usage, else finished.

**Holding on:** a finished period in which a percent brought more is kept until its end is 70 days old, so that it
does not vanish while its weeks still count. For seven days after its end a finished result that differs by more than
24 hours or 0.05 in the factor replaces it, and a running one removes it, because it had not ended. After that it no
longer changes, and its hours leave the search. A dearer result never changes it.

**Limits:** factors between 1/1.5 and 1.5 are mostly not found. Usage in claude.ai and on another computer is not
visible and shifts the value. A change of models beyond the weight above, or strongly differing weeks, can show as a
period for a while.

**Running for long:** a period that has been running for more than 28 days is the usual measure: it is no longer named
as a change, and the usual value is taken from its start on. The limit is set, not measured.

`tokentempo config detected_periods off` switches the detection off: nothing is listed and nothing converted any
more, at once. The kept periods stay stored and come back with `on`. The values of tokens per point stay, unmarked.

### Converting a finished detected period

A finished period in which a percent brought more (factor below 1, to two places) is converted like an
[announced period](#announced-periods), in the forecast, the figures in the normal tariff and the benchmark. A running
one and a dearer one are never converted.

- **The list goes first,** hour by hour; with `announced_periods off` there is none. An edge of less than 24 hours by
  which a detected period reaches beyond an announced one is left out: the search is less exact there than the list.
  What reaches further, for example an extended promotion, is converted.
- **One list to compute with:** the announced periods, the converted hours of the detected ones and your
  [own entries](#own-entries), without overlap, neighbors with the same factor joined. `week.metering.periods[]` shows
  them by source instead, `announced`, `own` or `detected`, each with its own factor. A detected period appears there
  only with the hours it converts.
- **Benchmark:** the benchmark file counts for one such list only. The collector computes it again after a collection
  that changed the list.

Why only after the end is in [ADR 0030](adr/0030-detected-periods-are-converted-only-after-they-ended.md).

## Own entries

With `tokentempo metering add` ([command](cli.md#metering-own-entries)) you say yourself how usage counted.

`tariff(hour) = (own entry with an end, else announced period, else finished detected period, else 1) · all lasting entries begun by then`

- **With an end** it is like a promotion: in its hours it counts instead of the list. A factor of 1 says that an
  announced or detected period did not apply to you. An announced period that own entries cover in full is no longer named.
- **Without an end** it is a lasting change, of the limit or the plan, and counts on top: after a switch to a plan with
  a quarter of the limit, `--factor 4` converts the earlier weeks to it.
- **When it is worth it:** after a switch to a smaller plan. Measured on one user's data, with a quarter of the old
  limit the forecast was 12 points off instead of 28 in the week of the switch. After a switch to a larger plan an
  entry helps in the first week only, later it does not or makes things a little worse.
- **Against detected periods:** a finished period in which a percent brought more that overlaps an entry with a factor
  and an end, or comes within 24 hours of it, is neither held nor converted, or the search would find your change again
  across the hours left out. A second real change right next to your entry is therefore not converted either. A lasting
  entry drops the held periods that end after its start, when it is added and when it is removed, and they are searched
  again.
- **Switching a report off** (`--ignore`): no badge, sentence or color for a detected period that overlaps the span.
  The list, held periods and the forecast stay as they are. `--factor 1` says something else: that no announced or detected
  period applied there, so none is converted.
- After a lasting entry no hour of the running tariff is the normal one, so `jump_share.total` of the benchmark is
  `null`.

## Band: width by days until the reset

The upper edge is `max(share value, point + w)` (the share value only from 10 % of the time and with at least 3 % profile share, otherwise `point + w`), the lower `max(used, point − w)`. The half width
`w = max(2, e)` has a minimum of 2 points. `e` depends on the whole days `h` until the reset
(`h = ceil((168 − hour) / 24)`, 1 to 7):

| Days until the reset | 7 and 6 | 5 | 4 | 3 | 2 | 1 |
|---|---|---|---|---|---|---|
| Table B, share of `point` | 0.41 | 0.17 | 0.09 | 0.09 | 0.09 | 0.08 |

Table B rests on ten log weeks, eight of them scored. It is the prior, not the display: With every
measured day the measured error of the benchmark (`by_distance`) mixes in:

`e(h) = (n · e_measured + 7 · table(7 − h) · point) / (n + 7)`

`n` counts start days with this distance, `e_measured` is their mean error in points. The benchmark measures it in
the normal tariff, so around an [announced period](../GLOSSARY.md#announced-period) it first counts with the mean
tariff of the hours still to come (a period at half rate that ends at hour 84 makes it 0.75 at hour 0 and 1 from
hour 84 on). The table is a share of `point` and is in the right tariff already. The weight 7 for the
table is set, not measured. A benchmark file is valid while it has the current `bench_version`, is at most 48 hours
old and was computed with the [converted periods](#converting-a-finished-detected-period) in use. Without a valid file the table alone applies. The confidence
(`confidence`) no longer enters the width.

## Benchmark: how well would each rule have hit

Once a day, and again when the list of [converted periods](#converting-a-finished-detected-period) changes, the collector (`collect`) recomputes in the
background how accurately each rule would have hit on your data,
without looking ahead: A case sees only data up to its start point. `k` comes from measured hours before
the start (the checked week counts only in the cold start, only up to the start), and the heights of earlier weeks never contain
the target week. A measured week is not checked from an hour at which 100 % were used, and a value of 100 % is
only a lower bound: a forecast above it counts as a hit (`miss`). Log weeks count activity, not percent, so they keep
the plain difference. All errors are points of the normal tariff (section "Figures in the normal tariff"). The result is `benchmark.json` (format in [cli.md](cli.md)); `tokentempo benchmark` shows it as a
table.

- **Fixed candidates:** blend (β 0.5), share (β 1), amount (β 0), linear, end value of the previous week and mean of earlier
  end values (the mean takes a [stopped week](../GLOSSARY.md#stopped-week) with its continued end, the previous week
  its end without the continuation). New candidates come only through a spec. The error is relative to the end value, at hours 24 to
  156 in steps of 6 hours, per day of the week and per week.
- **First day by hour:** The forecast already appears in the first hours of the week (blend, otherwise
  share value). The benchmark computes its error individually for hours 1 to 24, over the same weeks
  as above; every newly measured week improves the numbers by itself.
- **Cases by distance:** from every measured point in time to every later measured point in time of the same window,
  in points. `e_measured(h)` averages per start day (24-hour block from the start of the window) and then over the start days.
  A case with distance `h` fits only the start days 0 to 7 − `h`: The second half of the week learns in days, the
  start of the week in weeks.
- **Coverage:** share of the cases per start day whose measured value was below the upper edge, where `e` comes only from
  earlier start days.
- **Hint:** If another β (0.3 to 0.7) lowers the mean error at the week end over at least four measured
  weeks by more than 2 points, it appears in the result. β stays fixed; the hint changes no computation.
- **Jumps (`jump_share`):** sum of the increases of at least 2 points between two measurements of the same window
  divided by the usage of the week. Upper estimate for usage outside Claude Code (see
  [data-sources.md](data-sources.md)). Only hours in the normal tariff count, in the jumps and in the usage: at half
  rate every step of one whole point would become a jump of two. An increase that holds an hour of a period is left
  out, also the first reading of a week, which holds every hour before it. A week wholly inside a period does not appear.
- **Version and age:** The forecast reads the file only if `bench_version` (now 2) matches, `generated_at` is at most
  48 hours ago and `periods` equals the converted periods in use. Otherwise table B applies. If the case formation or the error measure changes, `bench_version` rises, and
  the numbers of the old version stand next to the new ones.

## Sentence under the bar

The app shows a sentence instead of a list of what was learned:
"Likely 80 % at the reset, about 95 % if the week runs high." The second number is the upper edge of the band, which is the
point plus the mean error, not a bound: on the measured weeks the week ended above it in about three of ten forecasts
([accuracy](accuracy.md)). If the upper edge rounded to whole percent is 100 or more, it says "if the week runs high, the limit is reached before the reset", without an upper edge only the first part. Too early
in the week the sentence stays "The week has just started.", at the limit it is omitted. Half values are
rounded up (52.5 gives 53). The header line still shows the range `low` to `high`.

## Cold start from the session logs

The [cold start](../GLOSSARY.md#cold-start) works like this:

- The collector reads `~/.claude/projects/**/*.jsonl` once an hour and keeps the [usage per hour](privacy.md#usage-per-hour). Its first run reads all logs that are still there. Claude Code deletes logs that were not active for `cleanupPeriodDays` (30 days if the setting is missing), so without a higher value the first run sees only about 4 of the 12 weeks used here; `tokentempo doctor` warns about it, and logs already deleted do not come back.
- Weight per answer: `input + output + cache_creation + 0.1 · cache_read`, deduplicated over `message.id` + `requestId`.
- From the stored usage come the hourly sums of the last 12 weeks, in `session_history.json`, written again after every collection, also when many weeks are measured. For hours from before all logs were still there, the higher of the stored usage and the file as it was counts; deleted logs shrink no hour.
- From this come: the rhythm (heat map), [log weeks](../GLOSSARY.md#log-week) (weight 0.5) and the following estimates.

## Estimates (initial fill only)

Everything estimated is visibly marked and is replaced by real measurements.

1. **Start of the week before the measurement began:** If the measurement begins in the middle of the week, the course before is reconstructed from the Claude Code activity of that week (otherwise from the profile) and scaled to the first real value. Drawn thinner and lighter, legend "estimated before the measurement began". Applies only if the first value is ≥ 1 %.
2. **Pace of the last 24 h:** uses this reconstruction and then carries the note "partly estimated".
3. **Earlier weeks without measurement:** activity of the week times [`k`](../GLOSSARY.md#k), the percent per unit of Claude Code activity. `k` is the sum of the measured increases divided by the activity of the same hours, over all finished measured weeks, each on its own and from its first measurement (a drop and its compensation cancel out, the jump at the reset never counts). Around an [announced period](../GLOSSARY.md#announced-period) both are converted to the running week's tariff first, so `k` stays the percent per activity at the normal rate, and each estimated week is shown in the tariff of its own hours. So these weeks no longer drift when the current week gets measured values. Only without such a week, and as long as no finished measured week delivers log activity with an increase, the current week calibrates (`used / activity`, from 5 % usage and 24 h of data); then `k` moves with every hour. Drawn hatched with "~". Where usage in claude.ai and the desktop app is missing, the values are too low.
4. **Replacing:** Every week with at least one measurement has its last measurement as its final value, without a limit on the start
   or end of the measurement (not hatched). A value is stored only on a change, so a gap after it means "no
   change seen". Only weeks entirely without measurement stay estimated. After about 8 weeks nothing is estimated any more.

The tile "Usual at this time" shows `S̄`, so the same value the blend computes with, without the floor: The tile shows the real value, even if the blend divides with the floor. If an estimated value is part of the mean (a week reconstructed only from the history, or an hour before its measurement began or after it hit the limit), "~" stands before the number, as with the earlier weeks in the course.

## Rejected for the weekly curve

The reasons for the blend, the fixed β and the model search are in [ADR 0004](adr/0004-the-week-end-is-forecast-from-a-blend.md), those for the width of the band in [ADR 0005](adr/0005-the-band-narrows-by-days-until-the-reset.md). In addition:

- **Table of observation periods:** would have counted almost every pause as "usage after a gap" (every pause ends
  with +1 from the fraction before), and `parse_statusline` sets `observed_at` to the call time, even if an
  idle session sends an old value. Instead `jump_share` as an upper estimate
  ([data-sources.md](data-sources.md)).
- **Safe reading before the reset** (forced reading 30 minutes earlier, marker "end uncertain"): would have wrongly marked a week
  whose last usage was early Wednesday (about 07:53) as uncertain. The last value is the
  week end, as `measured_weeks` assumes.
- **Band widths from earlier weeks at the same hour** (49 / 24 / 15 / 6 / 9 / 7 % per day): rested on only 2 to 7
  earlier weeks per point in time, too thin. Table B (0.41 / 0.17 / 0.09 / 0.09 / 0.09 / 0.08) rests on 10 log weeks,
  8 of them scored.
- **Calendar as an input:** not now; first measure whether the computation gets good enough without a calendar.
- **Hit display in the app** ("so far on average ±X"): does not answer whether the tokens last until the reset, and
  only that counts when looking at the app.

## 5-hour window

Linear extrapolation, since no rhythm is learned. Shown only if the data contains the window.

## Level for agents

`budget.json` (schema in [cli.md](cli.md)) takes over the direction per window as `level`, but with hysteresis:
A level changes only when the factor passes the boundary (1.0 or 1.25) by more than 0.05. So the level
does not jump between `→` and `↘` on every call when the week stands near factor 1. If a new
window begins or the previous observation is stale, the factor alone applies again. The hint from 90 % forecast has
2 percentage points of hysteresis.

The 5-hour window counts for the tightest level only from 20 % elapsed time, because the linear extrapolation fluctuates
strongly at the start. Whether the budget may influence a model choice (`decision_allowed`) depends only on
the week and its confidence; upgrading (`upgrade_allowed`) only once the accuracy is proven on real weeks.
