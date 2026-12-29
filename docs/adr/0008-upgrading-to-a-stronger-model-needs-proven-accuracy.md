# Upgrading to a stronger model needs proven accuracy

An agent may take a stronger model because of the budget only when `upgrade_allowed` is true: `decision_allowed` holds, the week level is `room`, and the [accuracy](../../GLOSSARY.md#accuracy) of the forecast has been checked on real earlier weeks and is within `agent_max_accuracy_error`. Definitions: [GLOSSARY.md](../../GLOSSARY.md).

Otherwise an uncertain forecast would trigger expensive runs.

## Considered Options

**Upgrading on confidence alone** (`decision_allowed`) was rejected: [confidence](../../GLOSSARY.md#confidence) measures how much material the rhythm rests on, not how well it has hit. It is not a probability of a hit.

## Consequences

Until the [benchmark](../../GLOSSARY.md#benchmark) has run for enough weeks, accuracy is `null` and `upgrade_allowed` stays false. A missing benchmark file has the same effect.

Forecasts from an hour with 100 % used always hit, so they are not checked, and a week that ended at 100 % counts a higher forecast as a hit ([ADR 0028](0028-weeks-at-the-limit-count-with-their-demand.md)).

The limit `agent_max_accuracy_error` is in points of the normal tariff, so that an announced period does not move it ([ADR 0029](0029-past-weeks-are-converted-by-a-shipped-list-of-periods.md)).
