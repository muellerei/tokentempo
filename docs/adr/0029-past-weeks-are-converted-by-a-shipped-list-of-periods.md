# Past weeks are converted by a shipped list of periods

tokentempo ships a list of [announced periods](../../GLOSSARY.md#announced-period), each with start, end and factor. Before the forecast reads the past, every earlier week and the session-log series are converted hour by hour to the tariff of the running week, including the tariff its remaining hours are known to have. `used` and `past_weeks` stay as Claude reported them.

During a promotion at half rate the same work shows as half the percent. Read as reported, the weeks of the promotion look quiet and lower the forecast long after it ended, and the normal weeks before it raise the forecast while it runs. The list is small and changes rarely, so it can ship with the program.

Only the two inputs change, the weeks and the log series. The profile, the blend, the band, the curves and the limit time compute as before and come out in the tariff of the running week.

## Considered Options

**Converting everything to normal percent and the result back** was rejected: it was equally accurate (at most 3 percentage points apart in every situation), but the forecast, band, curves, fair pace, the usual level and the limit time would each have to be converted back.

**Converting only earlier weeks, without the known end** was rejected: before the end of a period it was worse than doing nothing.

**Converting automatically as soon as tokens and percent drift apart** was rejected: the cause is then unknown, and normal weeks already vary by 17 %.

**Loading the list from the network** was rejected: tokentempo fetches nothing from the network unless the user turns that on.

**Doing nothing** was rejected: forecasts stay too low until the weeks of the period drop out of the last 10, and again with every period.

## Consequences

A new period needs a release, and only periods that apply to every model and plan without a break belong in the list. While a period runs and usage is very high, the forecast can miss by up to 2 points more than without the conversion, as long as weeks known only from the session logs count. [ADR 0028](0028-weeks-at-the-limit-count-with-their-demand.md) has the profile, the fair pace and `k` keep the reported values; around a period they read converted ones instead. The stop of a week is still read from the reported 100 %.
