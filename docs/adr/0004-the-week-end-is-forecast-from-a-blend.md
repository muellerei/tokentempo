# The end of the week is forecast from a blend of amount and share

The forecast end of the week is `used + R * (used / S)^beta`, the [blend](../../GLOSSARY.md#blend) of the typical rest `R` and the typical level `S` at this hour. `beta` is fixed at 0.5. The divisor `S` has a floor of 3 % of the mean week end, and the forecast exists from the first unit of usage. The share value (`used` divided by the profile share) stays as a fallback and as the lower anchor of the upper edge of the [band](../../GLOSSARY.md#band).

Decided after measuring on ten log weeks: the blend with `beta` 0.5 had a mean error of 15.9 %, the share alone 27.2 % and the amount alone 52.0 %. A quiet week used to look tight and a strong one too mild when only the share counted.

## Why `beta` is fixed

With one measured week and 5 to 7 test weeks, an improvement of 1 % is within the noise. A `beta` chosen on a rolling basis lay between 0.10 and 0.25 in the first weeks, which is overfitting. The [benchmark](../../GLOSSARY.md#benchmark) therefore only reports when another `beta` is clearly better and never changes the rule.

## Why a floor and a forecast from the first usage

Three steps led here, each after a measurement (2026-12-10):

1. The forecast first started after a fixed 10 % of the time. Measured on 8 earlier weeks (relative error against the final value): hour 4 65 %, hours 7 to 15 39 to 42 %, hour 17 (the old limit) 51 %, hours 18 to 24 49 to 54 %, hour 36 33 %, hour 48 22 %. A value existed in 7 of 8 weeks from hour 4 and in 8 of 8 from hour 7. The 10 % is no limit of quality.
2. Before 10 % of the time only the blend was allowed, not the share value. A real run at hour 8.4 with 5 % used had no blend value, and a profile share of 3.01 % gave 166 % and "slow down": the profile reaches 3 % early through its even run-in, and dividing by such a small share jumps.
3. A floor instead of a cut-off. With the floor the error was 65 to 72 % in hours 1 to 3 (4 to 5 of 8 weeks with a value), 35 to 49 % in hours 4 to 6 and, from hour 7, equal to the blend without floor. One point of usage moves the blend with floor by about 10 points and the old share value by 33 (real week: hour 2 with 1 % used 39 %, hour 3 56 %, hour 8 78 %, from hour 16 as before 76 %).

A rough forecast with a wide band is intended; a jumping point is not, because direction, notification and guard hang on it.

## Considered Options

**The share alone** was rejected (27.2 %), and so was **the amount alone** (52.0 %).

**A model search** (ridge regression, a conformal interval, up to 30 experiments) was rejected: with one measured week and 5 to 7 test weeks the gain would sit in the noise, ridge contradicts "standard library only", and a `beta` chosen on a rolling basis overfits.

**A cut-off at 10 % of the time, or at 3 % share,** was rejected for the floor, see above: it left the first hours without a value or let the share value jump.

**The straight line** remains only where nothing else has a value (and for the five-hour window).

## Consequences

The week has no value only while nothing is used and the typical level is under the floor, or when there are no comparable earlier weeks (then the share value serves, from 10 % of the time and 3 % share on). An earlier week that stopped at the limit enters the blend continued beyond the stop ([ADR 0028](0028-weeks-at-the-limit-count-with-their-demand.md)). Around an announced usage period, earlier weeks enter it converted to the rate of the running week ([ADR 0029](0029-past-weeks-are-converted-by-a-shipped-list-of-periods.md)). The width of the band, which absorbs the caution upwards, is in [ADR 0005](0005-the-band-narrows-by-days-until-the-reset.md).
