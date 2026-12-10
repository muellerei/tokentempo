# Old values carry an age mark from a limit the core names

When the app cannot read fresh values, or the values it has are old, it must not look current. The menu bar text gets a `~` in front and the tooltip names the time ("As of 14:05"). The window keeps the last real values with a banner that names the time and the error, and shows no number at all if nothing was ever read.

The limit from which the mark appears comes from the core: `tokentempo json` carries `snapshot.age_shown_after` (seconds), derived in one function (`age_shown_after` in `app.py`) as twice `stale_after_minutes`, 60 minutes by default. The statusline uses the same function for the age it appends, so the statusline and the app show an age from the same moment.

The app computes the age on its own clock: the age the core gave at the call plus the time since. A failed call leaves the data as it was, and the age keeps growing.

## Considered Options

**A fixed 60 minutes in the app** was rejected: it would be a second copy of the rule, and a changed `stale_after_minutes` would move the statusline and not the app.

**`snapshot.age_seconds` as the age** was rejected: the core computes it at the call and it stops growing once a call fails, which is exactly the case where the age matters.

**Sample data as the fallback after a failed read** (the behaviour before) was rejected: the sample shows invented numbers and curves as if they were real. They stay for the setup case without a core, where they are labelled as sample data.

## Consequences

An older core that names no limit shows no mark. The field is additive in version 2 of the `json` contract. The `~` is part of the menu bar text, so it counts toward its length limit. The Dock badge carries no mark; it is set again after a failed read but shows the last value.
