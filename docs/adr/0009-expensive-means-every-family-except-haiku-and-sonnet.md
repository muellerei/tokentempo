# "Expensive" means every model family except haiku and sonnet

At a tight level the [guard](../../GLOSSARY.md#guard) asks for every determined model family except `haiku` and `sonnet`. An unknown model id (`other`) therefore asks once too often rather than once too little. `unknown` (the family cannot be determined) does not count as expensive; there only the limit and the number of parallel runs decide.

A list of expensive families (formerly only `opus`) misses every new model, such as `fable`, until somebody extends it. The list of cheap families is short and stable.

## Considered Options

**A list of expensive families** was rejected for the reason above.

**Treating `unknown` as expensive** was rejected: without a family nothing is known about the cost, so only the limit and the parallel runs decide.

## Consequences

A new cheap family has to be added to the list, otherwise the guard asks for it. A new expensive family needs nothing.
