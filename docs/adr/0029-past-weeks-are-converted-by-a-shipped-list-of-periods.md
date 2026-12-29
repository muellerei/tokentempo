# Past weeks are converted by a shipped list of periods

tokentempo ships a list of [announced periods](../../GLOSSARY.md#announced-period), each with start, end and factor. Before the forecast reads the past, every earlier week and the session-log series are converted hour by hour to the tariff of the running week, including the tariff its remaining hours are known to have. `used` and `past_weeks` stay as Claude reported them.

During a promotion at half rate the same work shows as half the percent. Read as reported, the weeks of the promotion look quiet and lower the forecast long after it ended, and the normal weeks before it raise the forecast while it runs. The list is small and changes rarely, so it can ship with the program.

Only the two inputs change, the weeks and the log series. The profile, the blend, the band, the curves and the limit time compute as before and come out in the tariff of the running week.

## Considered Options

**Measuring accuracy and benchmark in the tariff of each week** was rejected: in simulations `accuracy` came out 6 to 9 % too low, which would have allowed upgrading too easily. **Converting only the finished error** was rejected too: it stayed 14 to 15 % off. Both leave the period in the figures, so accuracy, benchmark, jump share, rhythm and the pace ratio are computed wholly in the normal tariff. A week beyond 100 % there is held at 100 %.

**Converting everything to normal percent and the result back** was rejected: it was equally accurate (at most 3 percentage points apart in every situation), but the forecast, band, curves, fair pace, the usual level and the limit time would each have to be converted back.

**Converting only earlier weeks, without the known end** was rejected: before the end of a period it was worse than doing nothing.

**Converting automatically as soon as tokens and percent drift apart** was rejected: the cause is then unknown, and normal weeks already vary by 17 %. [ADR 0030](0030-detected-periods-are-converted-only-after-they-ended.md) later allows it for finished periods in which a percent brought more; a running one is still not converted.

**Loading the list from the network** was rejected: tokentempo fetches nothing from the network unless the user turns that on.

**Doing nothing** was rejected: forecasts stay too low until the weeks of the period drop out of the last 10, and again with every period.

## Consequences

A new period needs a release, and only periods that apply to every model and plan without a break belong in the list. Where a period does not apply after all, the setting `announced_periods` switches the whole list off. The Mac app does not name a period: it shows what the measurements show, and an announcement is not one of them. It only says how many past weeks were converted, because the bars would otherwise contradict the usual value. The price is that the app gives no notice before a period ends; `metering` in `json`, `budget --json` and `budget_status` does. While a period runs and usage is very high, the forecast can miss by up to 2 points more than without the conversion, as long as weeks known only from the session logs count. The profile, the fair pace and `k`, which keep the reported values of a week at the limit ([ADR 0028](0028-weeks-at-the-limit-count-with-their-demand.md)), read converted ones around a period. For the forecast, the stop of a week is still read from the reported 100 %; the figures in the normal tariff read it there.
