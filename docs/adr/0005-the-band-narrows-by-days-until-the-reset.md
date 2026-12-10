# The band narrows with the days until the reset

The half width of the [band](../../GLOSSARY.md#band) around the forecast depends on the whole days left to the reset: a fixed table (table B) at first, mixed more and more with the error the [benchmark](../../GLOSSARY.md#benchmark) measured on the user's own weeks each day, with a minimum of 2 points. The band is meant to get more accurate with every day, not only after weeks. [Confidence](../../GLOSSARY.md#confidence) no longer enters its width.

Table B holds the error as a share of the forecast for 7 and 6, 5, 4, 3, 2 and 1 days left: 0.41, 0.17, 0.09, 0.09, 0.09, 0.08. It rests on ten log weeks, eight of them rated. The weight of the table in the mix is set, not measured. Details: [forecast docs](../forecast.md).

The sentence below the bar says what the user needs to know: "At the reset probably X %, in the unfavourable case Y %." It answers whether the tokens last until the reset.

## Considered Options

**Widths from earlier weeks at the same hour** (49 / 24 / 15 / 6 / 9 / 7 % per day) were rejected: each rested on only 2 to 7 earlier weeks per point in time, which is too thin. Table B rests on ten log weeks.

**A hit display in the app** ("on average so far ±X") was rejected: it does not answer whether the tokens last until the reset, and only that counts when looking at the app. The same holds for listing what was learned.

**Confidence as the width** was rejected: it is an amount of material, not a probability of a hit.

## Consequences

Without a valid benchmark file the table alone applies. Its values are the prior, not the display: they give way to measured error as days pass.
