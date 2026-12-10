# The plan follows a learned weekly rhythm, not a straight line

The [fair pace](../../GLOSSARY.md#fair-pace) of a week is not a straight line from 0 to 100 %. It follows the [rhythm](../../GLOSSARY.md#rhythm) of the person: a weighted mean of cumulative share curves from the weeks seen so far, with an even pace as the starting assumption. Every new week moves the profile a little, so the forecast improves continuously instead of in fixed stages. The cold start comes from the [session logs](../../GLOSSARY.md#session-logs) of the last 12 weeks, and every estimate used as a starting fill is marked as such and replaced by real values.

A straight line ignores the weekly rhythm, so the forecast misses at both ends of the week. Measured on 8 earlier weeks (relative error against the final value, 2026-12-10), the straight line was off by 64 to 76 %. The learned rhythm is what sets tokentempo apart from comparable tools.

## Considered Options

**A straight line** was rejected for the week. It stays for the five-hour window, which has no rhythm to learn.

**Fixed stages of learning** (a different rule after one, two, three weeks) were rejected for continuous learning: a "version that gets better with time" needs no thresholds, and the weights in [the forecast docs](../forecast.md) let every week count a little.

## Consequences

The rhythm sees only Claude Code, not claude.ai or the desktop app, so estimates built from the logs run too low when much of the usage happens elsewhere. How the rhythm turns into the forecast is in [ADR 0004](0004-the-week-end-is-forecast-from-a-blend.md).
