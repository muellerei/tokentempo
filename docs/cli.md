# Command line

All calls go through `bin/tokentempo` in the data folder (`~/Library/Application Support/tokentempo/`). Every
command shows its options with `--help`.

| Command | Who calls it | What it does |
|---|---|---|
| `statusline` | Claude Code after every answer | reads the statusline JSON from stdin, stores the limits, updates `budget.json`, prints the statusline line |
| `collect [--force]` | launchd every 15 minutes, Mac app (`--force`) | restores a broken [history](#restoring-the-history), queries the sources when the statusline has delivered nothing for a while, keeps the [usage per hour](privacy.md#usage-per-hour) and computes the benchmark once a day |
| `collect --forget-names` | by hand, Mac app | removes the stored names from the usage per hour (below) |
| `json [--no-costs]` | Mac app | all data as JSON, fields and schema in the section `json` below; `--no-costs` skips the cost reports (`costs` and `costs_previous` are `null`); including `guard_stats` (guard) and `costs` (costs) |
| `setup [--origin PATH] [--no-statusline] [--guard] [--mcp] [--skill-link] [--replace-collector] [--core-only] [--dry-run]` | by hand once, `install.sh` | `tokentempo setup` installs for the current user, one line per step (below) |
| `teardown [--purge] [--dry-run]` | by hand, `uninstall.sh` | `tokentempo teardown` removes what `setup` installed (below) |
| `bootstrap [--force]` | by hand | reads the session logs now, however far behind, and writes the hourly values of the forecast; `--force` reads all logs again. While the folder `setup` noted cannot be listed, it reads nothing and says so in a sentence that names the folder. Else it prints `collected`, `cached` (already done this hour), `no-session-logs`, `busy` (another run is reading) or `failed` (exit code 1) |
| `config KEY VALUE` | by hand, Mac app (`api_fallback`, `language`, `detected_periods`, `collect_names`) | change a setting, see [settings.md](settings.md); a value the setting does not take (a switch takes `on`/`off`, `true`/`false`, `yes`/`no`, `1`/`0`; `language` takes `auto`, `de` or `en`) changes nothing and ends with exit 1; `detected_periods` takes effect at once and `budget.json` is written again, else the output ends with `(takes effect with the next collection)`. Only the named key changes in `config.json`; if the file cannot be used (no JSON object, empty, no rights, not UTF-8), the command changes nothing, says so on stderr (with line and column where known) and ends with exit 1 |
| `metering` | by hand | shows the announced periods, your own entries and the detected periods (below) |
| `metering add --from T [--to T] (--factor F \| --ignore)`, `metering remove --from T` | by hand | adds or removes an [own entry](#metering-own-entries) |
| `budget --json` | agents, hooks | budget state for agents (schema below) |
| `budget --reserve PERCENT [--json]` | agents via MCP, by hand | week factor after a planned use (below) |
| `budget --reserve-like BRANCH [--project PATH] [--days N] [--json]` | agents via MCP, by hand | like `--reserve`, share estimated from the tokens of a feature branch (below) |
| `costs [--json] [--days N] [--limit N] [--project PATH] [--branch BRANCH]` | by hand, agents via MCP | costs per project, branch and role, compact (below) |
| `costs --baseline [--force]` | by hand, once before the steering | starting state of the model shares (below) |
| `costs --compare-baseline [--days N] [--json]` | by hand, agents via MCP | model shares now next to the baseline (below) |
| `guard-stats [--days N] [--json]` | by hand, agents via MCP | look back at the guard: starts per decision, family and level (below) |
| `benchmark [--json]` | by hand | recomputes how accurately each rule of the week forecast would have hit (below); the collector writes the same once a day, and after a change of the [converted periods](forecast.md#converting-a-finished-detected-period), to `benchmark.json` |
| `doctor [--json]` | by hand, after setting up | checks the setup per item with ok, warning or error (below) |
| `mcp` | Claude Code (MCP registration) | read-only MCP server on stdio (below) |
| `guard` | Claude Code (PreToolUse hook for `Agent`) | guard: hint or question when the budget is tight (below) |

When `history.sqlite3` cannot be read (damaged, or locked by another process), `statusline` and `json` still answer
with exit code 0: the forecast then uses only the hourly values from the session logs, without the measured
percentages, and a line on stderr says so. Both wait at most 1 second per access for a lock, the collector 5. A
value the statusline could not store is stored by a later call. `benchmark` gives no result in that case. `doctor`
reports a [damaged](#doctor-checking-the-setup) file, and the next `collect` [restores it](#restoring-the-history).

## Restoring the history

The measured percentages are stored only in `history.sqlite3`. After each run that read the session logs (`collect`,
`bootstrap`), tokentempo copies it to `history-copy.sqlite3`; a copy that fails SQLite's quick check or cannot be
written leaves the older one in place and does not make the run fail. The history is restored when it is damaged, or
when it is missing, empty or has never finished a collection while the copy has: by `collect` before anything else,
and by the reading of the session logs (`collect`, `bootstrap`) and `collect --forget-names` before they write,
under the same lock as the writing, so that a `collect` whose first attempt failed tries again. A damaged file is
copied to `history-damaged.sqlite3` before; without a usable copy the history then starts empty. A damaged copy beside a
history that is gone or has never finished a collection is moved to `history-damaged.sqlite3` too, unless a file is
there already, and counts as such a restart. A locked file and one without permission are left alone. What was measured
after the copy was made is lost, usually a value or none; the collection then reads the logs since the copy again.
`collector.json` notes it as `history_restored`, and `doctor` tells it for seven days.

While a restore is still due, nothing is written over the copy. If it fails (a lock, a full disk) or the copy cannot
be read at the moment, a history that is damaged or has never finished a collection collects nothing: the run notes
the cause as `bootstrap_error`, `doctor` reports `failed`, `bootstrap` fails, and the next run tries the restore
again. Such a history also never replaces the copy.

## `json`: all data for the interface

`tokentempo json` prints a JSON object to stdout: everything the Mac app shows. The interface reads only this
object and otherwise calls only `collect --force`, `collect --forget-names` and `config` (the fixed list below). A core that delivers these fields replaces the
Python core without the interface changing. The interface ignores an unknown field (tolerant reading).

Nested fields are written with a dot (`week.factor`). `snapshot`, `week`, `five` and `rhythm` are `null` as long as
there is no data for them; their subfields are then missing too. Times are Unix seconds. Percentages are points
of the limit (0 to 100, for the forecast also above). Single values are rounded to three decimals, curves to two; what is not finite
(such as a factor without expected usage) is `null`.

| Field | Type | Meaning |
|---|---|---|
| `version` | number | schema, 2 (rule below) |
| `core_version` | text | version of the core that made the output (`__version__`); the app compares it with its own version and asks for `tokentempo setup` when they differ |
| `now` | number | time of the output |
| `api_fallback` | boolean | setting `api_fallback` (unofficial usage endpoint on or off) |
| `collect_names` | boolean | setting `collect_names` (names in the [usage per hour](privacy.md#usage-per-hour) on or off) |
| `names_stored` | boolean or `null` | whether the history or a file beside it may still hold names (folder, project, branch, agent role, skill or MCP server): a name in any hour of the [usage per hour](privacy.md#usage-per-hour) of the history or of its copy, a `--forget-names` whose rebuild of the file has not succeeded yet, a `history-damaged.sqlite3` that is still there, or what an interrupted copy or restore left behind; `false` also without any such file; `null` if the history cannot be read and no other file counts |
| `detected_periods` | boolean | setting `detected_periods` (the search for [detected periods](forecast.md#detected-periods) on or off) |
| `language` | text | the language of the output, resolved by the core: `de` or `en`. The setting `auto` resolves to the first language in the system's list of preferred languages that is `de` or `en`; if the list names neither, `LC_ALL` or `LANG` decides, else `en`. The interface takes all its texts in this language |
| `language_setting` | text | the setting `language` as stored: `auto`, `de` or `en` (an unknown stored value reads as `auto`); the interface shows it in its language switch |
| `snapshot` | object or `null` | the [snapshot](../GLOSSARY.md#snapshot); `null` without one |
| `snapshot.observed_at` | number | time of the measurement |
| `snapshot.source` | text | the source: `statusline`, `shared-cache` or `api` |
| `snapshot.plan` | text or `null` | plan name, known only if the endpoint delivered it |
| `snapshot.age_seconds` | number | age of the measurement in seconds |
| `snapshot.age_shown_after` | number | age in seconds from which a value is shown with its age: twice `stale_after_minutes`. The statusline appends the age from the same moment, and the app marks stale values with it |
| `week` | object or `null` | forecast of the 7-day window; `null` without an active week window |
| `five` | object or `null` | forecast of the 5-hour window; `null` without an active window |
| `collector` | object | state of the collector from `collector.json`; every subfield `null` as long as it was never set |
| `collector.last_run` | number or `null` | time of the last collector run |
| `collector.last_outcome` | text or `null` | outcome of the last run, such as `fresh`, `waiting`, `idle`, `changed`, `stale-no-fallback` |
| `collector.next_poll_at` | number or `null` | earliest time of the next query |
| `rhythm` | object or `null` | weekly rhythm (heat map data), also without a current state; `null` without data |
| `rhythm.matrix` | list | 7 × 24 numbers, fields see `rhythm`: fields |
| `rhythm.days` | number | days with data, see `rhythm`: fields |
| `rhythm.source` | text | present only with `"logs"`, see `rhythm`: fields |
| `rhythm.own_days` | number | present only with `"logs"`, see `rhythm`: fields |
| `guard_stats` | object or `null` | look back at the guard over `window_days` up to now, schema in the section `guard-stats`, plus `since`, `until` and `basis` (see "Field `costs` in `json`"); `null` if the report fails |
| `costs` | object or `null` | compact cost report over `window_days` up to now, schema and caching under "Field `costs` in `json`", with the estimated points per project in `projects`; `null` also with `--no-costs` |
| `guard_stats_previous` | object or `null` | the same look back over the week before the current one (`[week.starts_at − 7 d, week.starts_at)`), same fields as `guard_stats`; `null` without `week` (`basis: "last_7_days"`) or if the report fails |
| `costs_previous` | object or `null` | the same cost report over that previous week, same fields as `costs`; `null` without `week`, if the report fails, and also with `--no-costs` |

### `week` and `five`: fields of the forecast

Both objects have the same fields. `five` computes linearly and fills only the first fields; what is not computed for the
5-hour window is `null` or an empty list. Hours count from the start of the window
(`week`: 0 to 168).

| Field | Type | Meaning |
|---|---|---|
| `week.window`, `five.window` | text | name of the window: `seven_day` or `five_hour` |
| `week.status`, `five.status` | text | the [level](../GLOSSARY.md#level): `early` (too early: no usage in the week yet, or without comparable weeks before 10 % of the time), `room` (factor from 1.25), `onpace` (from 1), `ease` (below 1, the limit is reached before the reset), `limited` (limit reached) |
| `week.stage`, `five.stage` | number | the [stage](../GLOSSARY.md#stage) of the forecast: 1 without prior knowledge, 2 with learned weeks, 3 with verified accuracy (`accuracy`) |
| `week.used`, `five.used` | number | used share of the limit in percent |
| `week.elapsed`, `five.elapsed` | number | elapsed share of the window in percent |
| `week.point`, `five.point` | number | expected usage at the reset in percent; `week`: blend of amount and share with a floor for `S̄` (from the first usage of the week), without comparable weeks the share value (only from 10 % of the time), otherwise linear (see [forecast.md](forecast.md)) |
| `week.low`, `five.low` | number or `null` | lower bound of `point`: `point` minus the half band width (at least 2 points), not below the usage; `null` without a forecast from the rhythm |
| `week.high`, `five.high` | number or `null` | upper bound of `point`: `point` plus the half band width, at least the share value; `null` without a forecast from the rhythm |
| `week.factor`, `five.factor` | number or `null` | the [factor](../GLOSSARY.md#factor); `null` when nothing more is expected and as long as the status is `early` |
| `week.target_now`, `five.target_now` | number | [fair pace](../GLOSSARY.md#fair-pace) now (percent) |
| `week.limit_at`, `five.limit_at` | number or `null` | the [limit time](../GLOSSARY.md#limit-time); `null` if the limit is not expected |
| `week.daily_budget`, `five.daily_budget` | number or `null` | percentage points per remaining day until the limit is reached; `week` only |
| `week.pace_24h`, `five.pace_24h` | number or `null` | usage of the last 24 hours in percentage points; `week` only |
| `week.pace_avg_24h`, `five.pace_avg_24h` | number or `null` | mean usage per 24 hours since the start of the window; `week` only, from one hour of window time |
| `week.pace_ratio`, `five.pace_ratio` | number or `null` | usage of the last 24 hours divided by the mean per 24 hours of this week, both at the [normal rate](forecast.md#figures-in-the-normal-tariff) and not capped at the limit, so that an [announced period](../GLOSSARY.md#announced-period) does not move it; 1 is the week's own pace; `null` in the first 24 hours of a week and without usage; `week` only |
| `week.typical_now`, `five.typical_now` | number or `null` | the [typical level](../GLOSSARY.md#typical-level) now (percent), measured or estimated from the history; the same quantity `S̄` that the blend computes with; in the tariff of the running week; can be above 100, because a week that hit the limit is [continued](forecast.md#weeks-at-the-limit) beyond it and a normal week can count more than 100 after an [announced period](forecast.md#announced-periods) at half rate ended; `null` without earlier weeks; `week` only |
| `week.typical_weeks`, `five.typical_weeks` | whole number or `null` | over how many weeks `typical_now` is the mean (the last weeks the blend uses, at most `MAX_BLEND_WEEKS`); the app names it on the tile "Usual at this time"; `null` without `typical_now`; `week` only |
| `week.typical_now_estimated`, `five.typical_now_estimated` | boolean | `true` if `typical_now` contains at least one week that did not measure this hour (reconstructed only from the Claude Code history, or from before its measurement began, or from after it hit the limit); the display then puts "~" before the number; without `typical_now` `false` |
| `week.accuracy`, `five.accuracy` | number or `null` | the [accuracy](../GLOSSARY.md#accuracy): mean error of the blend (`point`) in percentage points, checked on earlier weeks, each only at mid-week and only if it measured that hour and was below 100 % then; for a week that ended at 100 % a forecast above it counts as a hit; the points are those of the [normal tariff](forecast.md#figures-in-the-normal-tariff); `null` as long as fewer than three weeks can be checked (at least five weeks with measurement); `week` only |
| `week.weeks_of_history`, `five.weeks_of_history` | number | number of finished, fully observed [measured weeks](../GLOSSARY.md#measured-week) (weeks begun mid-week feed into `confidence`, `measured_days` and `accuracy` but are not counted here) |
| `week.confidence`, `five.confidence` | number | the [confidence](../GLOSSARY.md#confidence) from 0 to 1; the display does not name it, it only controls the budget decision (the band width does not depend on it) |
| `week.measured_days`, `five.measured_days` | number | measured days the forecast learns from: sum of the own measured hours of all past weeks in the profile (from the first measured value, a full week 7.0) divided by 24, one decimal; the current week does not count; `five` always 0 |
| `week.log_weeks`, `five.log_weeks` | number | number of [log weeks](../GLOSSARY.md#log-week) |
| `week.resets_at`, `five.resets_at` | number | time at which the window is reset |
| `week.starts_at`, `five.starts_at` | number | start of the window |
| `week.curve`, `five.curve` | list | expected course as pairs `[hour, percent]` from now to the end; `five` empty |
| `week.band`, `five.band` | list | uncertainty band as triples `[hour, lower, upper]`, scaled like `curve` between `low` and `high`; the width follows the days until the reset (table and daily learned error, [forecast.md](forecast.md)); `five` empty |
| `week.fair_curve`, `five.fair_curve` | list | learned fair course as pairs `[hour, percent]`; empty as long as nothing is learned, then an even pace applies |
| `week.current_hourly`, `five.current_hourly` | list | usage of the running window per hour (cumulative, percent), hour 0 to now; `five` empty |
| `week.reconstructed_until`, `five.reconstructed_until` | number | hours before this value in `current_hourly` are estimated, not measured (the measurement began in the middle of the week); 0 without an estimate |
| `week.reconstructed_value`, `five.reconstructed_value` | number | first measured value if `reconstructed_until` is greater than 0, otherwise 0 |
| `week.pace_24h_estimated`, `five.pace_24h_estimated` | boolean | `pace_24h` reaches into the estimated part |
| `week.past_weeks`, `five.past_weeks` | list | final values of earlier weeks with at least one measurement (final value = last measurement, also with a late start of measurement and no matter how long before the change) as pairs `[reset time, percent]`, at most the last 8; as Claude reported them, never converted for an [announced period](../GLOSSARY.md#announced-period); `five` empty |
| `week.estimated_weeks`, `five.estimated_weeks` | list | estimated final values of earlier weeks from the session logs (activity times `k`, the percent per activity from the measured hours of finished weeks, every hour weighted with the tariff it had then, see [announced period](../GLOSSARY.md#announced-period)), same form; only for weeks entirely without measurement, `five` empty |
| `week.metering`, `five.metering` | object or `null` | [announced and detected periods](forecast.md#converting-a-finished-detected-period) behind the forecast; `null` while no period touches the running week, no past week was converted and no [own entry](#metering-own-entries) is named; `week` only |
| `week.metering.factor` | number | how much usage counts in the running hour against normal (0.5: half) |
| `week.metering.repriced_weeks` | whole number | past measured weeks that were converted to the running week's tariff |
| `week.metering.periods[]` | list | the periods that touch the running week, in the order they start, and own entries with an end that ended before it, but within the last 70 days (`phase` `ended`), also with a factor of 1; empty if only past weeks were converted. Entries that only switch a report off (`--ignore`) are not in `json` |
| `week.metering.periods[].start`, `.end` | number | start and end of the period (Unix seconds) |
| `week.metering.periods[].factor` | number | how much usage counts inside the period |
| `week.metering.periods[].source` | text | `announced` (the shipped list), `own` (an [own entry](#metering-own-entries) with an end) or `detected` (a finished [detected period](forecast.md#detected-periods) the forecast converts; only the hours it converts) |
| `week.metering.periods[].phase` | text | `upcoming`, `running` or `ended` at the time of the output |
| `week.metering.changes[]` | list | the [own entries](#metering-own-entries) without an end that hold in the running week or began before it, by start; empty without any |
| `week.metering.changes[].start` | number | from when on the change holds (Unix seconds, a full hour; can lie later in the running week) |
| `week.metering.changes[].factor` | number | how much usage counts from then on against before, on top of the periods |
| `week.percent_change`, `five.percent_change` | object or `null` | a [detected period](forecast.md#detected-periods) to tell about, see [percent change](#percent-change); `week` only, `five` always `null` |
| `week.percent_change.from` | whole number | start of the period (Unix seconds, a full hour) |
| `week.percent_change.until` | whole number or `null` | end of the period; `null` while it is `running` |
| `week.percent_change.ratio` | number | how much more a percent brought than in the rest of the time, three decimals: above 1 more, below 1 less (1 divided by the factor of the period; it is adjusted for the mix of models and therefore not the quotient of the values in `tokens_per_point`) |
| `week.percent_change.phase` | text | `running` or `ended` |
| `week.tokens_per_point`, `five.tokens_per_point` | object or `null` | how many tokens a percent brought, see [tokens per point](#tokens-per-point); `week` only, `five` always `null` |
| `week.tokens_per_point.now` | number or `null` | million weighted tokens per point in the running week |
| `week.tokens_per_point.usual` | number or `null` | the same over the hours of the last ten weeks outside every detected period |
| `week.tokens_per_point.weeks[]` | list | one entry per week, or per part of a week a detected period touches, oldest first |
| `week.tokens_per_point.weeks[].reset` | whole number | reset of that week (Unix seconds); the parts of one week share it |
| `week.tokens_per_point.weeks[].value` | number | million weighted tokens per point |
| `week.tokens_per_point.weeks[].points` | number | percentage points measured in these hours |
| `week.tokens_per_point.weeks[].tokens` | number | million weighted tokens in these hours |
| `week.tokens_per_point.weeks[].opus_share` | number or `null` | share of Opus in these tokens, 0 to 1 |
| `week.tokens_per_point.weeks[].changed` | text or `null` | `more` or `less` in the hours of a detected period, else `null` |
| `week.tokens_per_point.weeks[].running` | boolean | the entry belongs to the running week |
| `week.tokens_per_point.course` | list | pairs `[end, value]`, oldest first: the value over the 48 hours before `end` (Unix seconds) |
| `week.tokens_per_point.usual_range` | list or `null` | `[low, high]`, the usual spread of the course |

The table names `week.…` and `five.…` in one line; the interface reads both objects the same way.

### Percent change

`percent_change` names the running [detected period](forecast.md#detected-periods), else the last finished one that
reaches into the running week. It is `null`

- without such a period,
- once a period has been running for more than 28 days (it is the usual measure then; `usual` and `usual_range` are
  computed from its start on),
- while the setting `detected_periods` is off,
- when one of your [own entries](#metering-own-entries) with `--ignore` overlaps the period.

It says what was measured, never why.

### Tokens per point

`tokens_per_point` is computed after every collection from the [usage per hour](privacy.md#usage-per-hour) and your own
measurements of the week limit, and stored; `json` only reads it. Tokens are in millions and weighted as everywhere
(cache reads count a tenth), without the extra model weight of the search, so more Sonnet raises the value without any
period. Every value is a sum of tokens divided by the sum of points over the hours the
[search](forecast.md#detected-periods) looks at, so without fast mode, and only Claude Code counts.

The whole object is `null` before the first collection has written it (and `five.tokens_per_point` always). Inside it:

- `now`: `null` under 10 points in the running week. While a period is running it covers only that period's hours in
  the week and needs 4 points. Also `null` when the stored values are from a week before the last reset, and without
  a measurement in the running week.
- `usual`: `null` under 10 points outside every period.
- `weeks[]`: at most the last eight weeks. A week under 10 points is left out. A week a period touches has up to three
  entries (usual, `more`, `less`), each from 4 points, in the order they start; a part under 4 points is left out.
  Empty without measurements.
- `course`: every 3 hours over eight weeks, the last `end` is the full hour of the computation; a value is `null` under
  4 points in its 48 hours, also before your first measurement. Empty without measurements.
- `usual_range`: the 10th and 90th percentile of the course values whose 48 hours touch no period; `null` under 20 such
  values.

Where periods overlap, an hour belongs to one of them: the running one, else a finished one that brought more, else one
that brought less. A period running for more than 28 days marks no entry. With `detected_periods` off the values stay,
`changed` is `null` everywhere and no week is split.

### Versioning

`version` is the schema of `json` (2 today). As with `budget --json`: A field that is dropped, renamed or changes
type or meaning raises `version`. A new field does not raise it; the interface ignores fields it
does not know. So `until` and `basis` in `costs` and `guard_stats`, and the new `costs_previous` and `guard_stats_previous`, leave `version` at 2: `costs` stays a report over `window_days` up to now, only
the length of that window is no longer always 7 days. A contract test (`tests/test_app.py`) compares the field names of these tables with the output
and fails as soon as one of the two sides has one more field.

## Calls of the Mac app

The app starts only these calls, each as one entry of a fixed list in the shell (no shell, time limit 30 s; `json` and the `collect` calls 100 s):

| Call | Meaning |
|---|---|
| `json` | read all data with the [cost reports](#field-costs-in-json), only while the window is visible and the costs are on |
| `json --no-costs` | read all data without them: every refresh starts with this call |
| `collect --force` | query the sources now |
| `collect --forget-names` | remove the [stored names](#collect---forget-names-remove-stored-names), after the question in the settings |
| `config api_fallback on`, `config api_fallback off` | switch the unofficial usage endpoint |
| `config language auto`, `config language de`, `config language en` | set the language of the core, the statusline and the app |
| `config detected_periods on`, `config detected_periods off` | switch the search for [detected periods](forecast.md#detected-periods) |
| `config collect_names on`, `config collect_names off` | switch the storing of [names](privacy.md#usage-per-hour) |

Any other argument list, also another value for one of these settings, is refused by the shell without starting a process.

## `budget --json`: contract for agents

Prints the contents of `budget.json` if its observation is fresh, otherwise recomputes from the stored
state. Exit code always 0. `version` follows the rule under "Versioning" above: a new field does not raise it.

Without data or with a stale observation (older than `stale_after_minutes`):

```json
{"version": 2, "status": "unknown"}
```

In this case only `version` and `status` appear (plus `observed_at` if known); `decision_allowed` and `upgrade_allowed` are missing. Missing means: no decision. A reader does not intervene on `unknown`.

With data:

```json
{
  "version": 2,
  "written_at": 1796071800,
  "observed_at": 1796071626,
  "status": "ok",
  "plan": "Max 20x",
  "tightest": "week",
  "decision_allowed": true,
  "upgrade_allowed": false,
  "windows": {
    "week": {"used_pct": 67.0, "forecast_pct": 99.5, "factor": 1.016, "level": "onpace", "hint": true,
             "reset_at": 1796330340, "elapsed_pct": 73.0, "confidence": 0.67, "accuracy": null, "limit_at": null,
             "metering": {"factor": 0.5, "repriced_weeks": 4,
                          "periods": [{"start": 1795888800, "end": 1796493600, "factor": 0.5, "phase": "running"}]},
             "percent_change": null},
    "five": null
  }
}
```

| Field | Meaning |
|---|---|
| `version` | schema version, currently 2 |
| `written_at` | time of the last write (Unix seconds); only in the file and for a freshly computed state |
| `observed_at` | time of the underlying observation; decisive for freshness |
| `status` | `ok` or `unknown` (also if the week window is missing) |
| `plan` | plan as display text, such as `Max 20x`, or `null` |
| `tightest` | `week` or `five`: window with the smaller factor; windows with status `early` and the 5-hour window under 20 % of its time do not count; `null` if none counts |
| `decision_allowed` | [`decision_allowed`](../GLOSSARY.md#decision-allowed): week window not `early` and confidence ≥ `agent_min_confidence`; only then may the budget influence a model choice |
| `upgrade_allowed` | [`upgrade_allowed`](../GLOSSARY.md#upgrade-allowed): `decision_allowed`, week level `room` and backtest error (`accuracy`) present and ≤ `agent_max_accuracy_error` |
| `windows.week`, `windows.five` | per window the values below or `null` |
| `used_pct` | usage in percent (one decimal) |
| `forecast_pct` | forecast at the reset in percent |
| `factor` | the factor; `null` when nothing more is expected or as long as `level` is `early` |
| `level` | `early`, `room`, `onpace`, `ease`, `limited`, with hysteresis (see [forecast.md](forecast.md)) |
| `hint` | the hint: forecast ≥ 90 %, with 2 points of hysteresis |
| `reset_at` | reset of the window (Unix seconds) |
| `elapsed_pct` | elapsed time of the window in percent |
| `confidence` | confidence of the forecast (0 to 1); always 0 in the 5-hour window |
| `accuracy` | mean error of the blend (backtest) in percentage points of the [normal tariff](forecast.md#figures-in-the-normal-tariff), only once at least three weeks can be checked (at least five weeks with measurement in total), otherwise `null` |
| `metering` | [announced, detected and own periods](forecast.md#own-entries) behind the week forecast, so that a reader can explain why it changed; `null` while no period touches the running week, no past week was converted and no own entry is named; always `null` in the 5-hour window |
| `metering.factor` | how much usage counts in the running hour against normal (0.5: half) |
| `metering.repriced_weeks` | past measured weeks that were converted to the running week's tariff |
| `metering.periods[]` | the periods that touch the running week, in the order they start; empty if only past weeks were converted; an own entry with an end stays for 70 days after it |
| `metering.periods[].start`, `.end` | start and end of the period (Unix seconds) |
| `metering.periods[].factor` | how much usage counts inside the period |
| `metering.periods[].source` | `announced`, `own` or `detected`, as `week.metering.periods[].source` in `json` |
| `metering.periods[].phase` | `upcoming`, `running` or `ended` at the time of the computation; without new measurements `budget.json` is recomputed only every 5 minutes, so it can lag that long |
| `metering.changes[]` | own entries without an end, as `week.metering.changes[]` in `json` |
| `metering.changes[].start`, `.factor` | from when on the change holds (Unix seconds) and how much usage counts from then on against before |
| `percent_change` | a [detected period](forecast.md#detected-periods) in which a percent brought more or fewer tokens than usual, as `week.percent_change` in `json`, see [percent change](#percent-change); `null` without one and always in the 5-hour window. A `budget.json` written before this field existed lacks it until it is written again |
| `percent_change.from` | start of the period (Unix seconds) |
| `percent_change.until` | end of the period; `null` while it is running |
| `percent_change.ratio` | how much more a percent brought than in the rest of the time: above 1 more, below 1 less |
| `percent_change.phase` | `running` or `ended` |
| `limit_at` | expected time of the limit (Unix seconds, estimate, source like `limit_at` in `json`); `null` for `early`, for `limited` (limit already reached) and if it would lie after `reset_at` |

`budget.json` is written by `statusline`, `collect`, `json`, `budget` (also with `--reserve` and `--reserve-like`),
`config announced_periods` and `config detected_periods` when they change the setting, and the MCP tools `budget_status` and `reserve`, under a file lock and
atomically, only if `status`, `tightest`, one of the flags, `level`, `hint`, `used_pct`, `forecast_pct`
(whole percent), `metering` or `percent_change` changes (`limit_at` triggers no write), otherwise at most every 5 minutes. The statusline recomputes the forecast only if the
state has changed or the file is older than 5 minutes.

## `budget --reserve` and `--reserve-like`: factor after a planned use

`--reserve PERCENT` names the week factor that would remain if a [reserve](../GLOSSARY.md#reserve) of `PERCENT` percentage points of the weekly limit
were used up (a number from 0 to 100, otherwise a parser error). It is computed like the factor of the budget state (`pace_factor`):
usage and forecast rise by the share, the expected remaining usage stays. The basis is the week row of
`budget.json`.

`--reserve-like BRANCH` estimates the share from the [weighted tokens](../GLOSSARY.md#weighted-tokens) of the branch in the cost report (same
weighting as `costs`): branch tokens ÷ tokens of a typical week × percent of the limit that this week
used up (calibration as in the forecast: the same [`k`](../GLOSSARY.md#k) from the measured hours of finished weeks, in the [cold start](../GLOSSARY.md#cold-start) from the
current week, `forecast.estimate_log_weeks`, median over the reconstructed earlier weeks). The percent are those of the tariff that holds now, so during an [announced period](../GLOSSARY.md#announced-period) at half rate the same tokens take half the share. The output is always a rough estimate (`"estimate": true`, text `rough estimate`). Measured
features are branch items (`kind` `feature`) with tokens in the window, in all projects; `no_feature` and `no_branch`
do not count. Under 5 there is no numeric value (`no basis`). If the branch occurs in several projects,
the project that contains the working directory (or lies within it) applies; with `--project PATH` it is
explicit. A project includes its subfolders and worktrees, whose tokens are summed. If none of these is found,
`ambiguous` appears. The window is 14 days (`--days N`); reading the logs takes about 6 s per 14 days.

Without `--json` a short text appears, with `--json` an object: the common fields always, the fields "branch only"
only with `--reserve-like`. `budget` alone always prints JSON. The MCP tool `reserve` delivers the same
object. `project` and `days` belong only to `--reserve-like`: With a fixed share they are an error (parser error
on the CLI, `isError` for the MCP tool). Without a valid budget the text says `Budget unknown` (`Budget unbekannt` with `language` set to `de`). The text follows the setting `language`; `note` in the JSON is a fixed English text and stays so.

`reserve_pct` can be above 100 with `--reserve-like` if the branch used more than a typical week
yields. The value is not capped; the factor is then 0.

| Field | Meaning |
|---|---|
| `version` | schema version, 2 |
| `status` | `ok`; `unknown` (no fresh budget); branch only: `no_basis` (under 5 measured features), `no_calibration` (no earlier weeks with activity in the session logs), `branch_not_found` (in the window or project), `ambiguous` (several projects, none chosen) |
| `estimate` | `true` with `--reserve-like`, otherwise `false` |
| `reserve_pct` | share of the weekly limit in percentage points, `null` without a value |
| `factor` | week factor after the use, `null` without a value (no budget, no share, level `early`, no expected remaining usage) |
| `factor_now` | current week factor, `level` and `decision_allowed` of the week row (read as in `budget`) |
| `note` | branch only, fixed English text: `rough estimate`, and if a value is missing the reason (`no basis`, `branch not found in the window`, `branch in several projects, give the project`, `no calibration from the session logs`, `budget unknown`) |
| `branch`, `projects` | branch only: the searched branch and the projects found |
| `features_measured`, `min_features` | branch only: number of measured features in the window and the minimum number (5) |
| `feature_tokens` | branch only: weighted tokens of the branch (whole number) |
| `typical_week_tokens`, `typical_week_pct` | branch only: weighted tokens (whole number) and limit percent of the typical week |
| `window_days` | branch only: length of the window |

## `costs`: costs per feature and role

Sums the tokens of the session logs per project (`cwd`) and Git branch (a [feature](../GLOSSARY.md#feature)), split by [model family](../GLOSSARY.md#model-family) and
main session versus subagents, plus per role and model family. Without options two tables (language by the setting `language`, decimal comma in German), with `--json` the schema
below (fixed English field names and values in every language). Period: the last `--days N` days (default 14, as with `--baseline`; fractions allowed). Reads only
timestamps, token counts, model, branch, project path and from `meta.json` only `agentType` and `toolUseId`, from
`guard-log.jsonl` only `toolUseId`, `subagent_type`, `family`, `level` and `factor`. Message text and task text (`description`)
are never read or printed. Weighting, dedupe and subagent detection as with `--baseline`.

Branches `main`, `master` and `HEAD` run under the item with `kind` `no_feature`, entries without a branch under
`no_branch`; both carry `feature: null`, and per project there are both as items of their own. A subagent's role comes from `agentType` of its `meta.json`, failing that from `subagent_type` of the
start in the `guard-log` (linked through `toolUseId`); without either it is `unknown`. The model family is the
one that actually ran according to the transcript, not the requested one.

| Field | Meaning |
|---|---|
| `generated_at`, `since`, `window_days`, `files` | as with `--baseline` |
| `until`, `basis` | only in `json`: end of the period (Unix seconds) and what the period is, see "Field `costs` in `json`" |
| `total_weighted`, `raw` | sums over everything: weighted (whole number) and raw per token kind |
| `families.<family>` | sum per model family (`weighted`, `raw`), over all items |
| `main`, `subagent` | sum per main session and subagents (`weighted`, `raw`), over all items; inside it `families` with the same sums per model family |
| `limit`, `filter` | the cut applied and the filters (`project`, `branch`, each `null` without a filter) |
| `features_total`, `features_omitted` | number of all feature items and how many are missing because of `limit` |
| `roles_total`, `roles_omitted` | the same for `roles[]` |
| `features_omitted_weighted`, `roles_omitted_weighted` | only in `json` (`costs` and `costs_previous`): the weighted tokens (whole number) of the rows left out of `features[]` and `roles[]`, summed over the full list before the cut; `0` if nothing is left out. `costs --json` and the MCP tool `costs` do not carry them |
| `projects[]` | only in `json` (`costs` and `costs_previous`): points of the weekly limit per project, an estimate, see "Points per project" under "Field `costs` in `json`"; at most 50 entries, descending by `weighted`; `null` without any project name and if the usage per hour cannot be read |
| `projects[].project` | [project](../GLOSSARY.md#project) of the usage per hour, control and bidi characters replaced by `?`; `null` for the hours stored without a name |
| `projects[].weighted` | weighted tokens (whole number) of the project stored for the week, fast mode included |
| `projects[].points` | estimated percentage points of the weekly limit, three decimals; `null` under 10 measured points in the week |
| `projects[].estimate` | always `true` |
| `projects_omitted_weighted` | only in `json`: the weighted tokens (whole number) of the projects left out of `projects[]`; `0` if nothing is left out. `costs --json` and the MCP tool `costs` carry neither of the two fields |
| `features[]` | per project and branch, descending by `weighted` |
| `features[].project` | working directory of the session (`cwd`), `null` if unknown |
| `features[].feature` | branch name, `null` for `no_feature` and `no_branch` |
| `features[].kind` | `feature`, `no_feature` or `no_branch` (says why `feature` is missing) |
| `features[].weighted`, `raw` | sum of the item |
| `features[].main`, `.subagent` | `weighted`, `raw` and `families.<family>` with `weighted` and `raw` |
| `roles[]` | per role and model family (subagents only), descending by `weighted` |
| `roles[].role`, `.family` | `agentType` (or `unknown`) and `opus`, `sonnet`, `haiku`, `fable`, `other`, `unknown` |
| `roles[].agents` | number of subagent transcripts |
| `roles[].weighted`, `raw` | sum of the role in this family |
| `roles[].levels` | number of runs per level at the start (`level` from the `guard-log`), empty without an entry |
| `roles[].requested` | number of runs per requested model family (`family` from the `guard-log`), for comparison with `family` (ran); empty without an entry |
| `roles[].factor_median` | median of `factor` (usage factor of the tightest limit at the start) over the starts with a number, `null` without a value |

Weighted tokens appear as a whole number. Rounding happens only at output, the sums compute with the unrounded
values: The sum of rounded items may therefore differ from `total_weighted` by a few units.

### Compact output

By default `costs` shows the largest `--limit` (default 10, `0` = all) items per list (`features[]` and
`roles[]`, by `weighted`). The sums (`total_weighted`, `raw`, `families`, `main`, `subagent`) stay those over
all items; `features_omitted` and `roles_omitted` say how many are missing. The table then writes
"+N more" under the list. Reason: With 263 features and 29 roles it came to 217,594 characters, more than Claude
Code appends from an MCP tool. A compact default output was chosen instead of a second output form, so that
command and tool keep the same JSON. Measured against a copy of the real data (read only): before 218,519
characters, with 20 items per list 28,184 (too much for the target under 20,000), with 10 items 15,937 characters (the
MCP answer including the envelope 17,465). That is why the default is 10. The report itself stays complete, `reserve-like` reads
it uncut; the cut happens only at output.

- `--project PATH`: only items of this project. The match works in both directions: items in subfolders and
  worktrees of the path, but also in parent folders (the same match as with `--reserve-like`). `~` is
  resolved, a relative path (`.`) applies from the working directory. Sums and `roles[]` then apply only to these
  items. The table names an active filter in one line under the title.
- `--branch BRANCH`: only items of this branch (the real branch name, also `main`).
- Invalid values (`limit` not a whole number from 0 to 100000, empty `project` or `branch`) are rejected by one central
  check: parser error with exit 2, in the MCP tool an error answer. `--baseline` does not know the options.

`budget --reserve-like` computes with the full report, not with the cut output.

The latitude is not in the `guard-log` and is therefore missing from the report. The table shows `requested` (column
"requested") and `factor_median` (column "Factor").

Limits of the fields from the `guard-log`:

- The log keeps 35 days (`LOG_KEEP_SECONDS` in the guard). With a window larger than `--days 35`,
  `levels`, `requested` and `factor_median` cover only the last 35 days; older runs have no entry there, the
  role then comes from `meta.json` alone.
- A subagent whose transcript contains answers of two model families is counted in both rows of `roles[]`
  (`agents`, `levels`, `requested`, `factor_median`); the tokens are distributed over the rows.

## `costs --baseline`: starting state before the steering

Records once the [baseline](../GLOSSARY.md#baseline): how the weighted tokens of the last 14 days are distributed over main session and subagents and within them
over the model families, and writes that to `baseline.json` in the data folder. After 4 weeks of steering
the same value is collected again and compared with this one. A second call does not overwrite the file
(exit 1); `--force` collects anew.

Tokens are weighted as in `costs`. Duplicate entries
(same `message.id` and `requestId`) count once, answers with the model `<synthetic>` not at all. A subagent is
an entry with `isSidechain` or from a file under `subagents/`.

| Field | Meaning |
|---|---|
| `generated_at`, `since` | end and start of the period (Unix seconds) |
| `window_days` | length of the period, 14 |
| `files` | session logs read |
| `total_weighted` | weighted tokens in total |
| `roles.main`, `roles.subagent` | `weighted`, `share` (share of all weighted tokens, 0 to 1) and `families` |
| `roles.<role>.families.<family>` | `weighted` and `share` per `opus`, `sonnet`, `haiku`, `fable`, `other` (unknown ID) or `unknown` (without a model) |
| `raw` | raw sums per token kind (`input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`) |

## `costs --compare-baseline`: comparison with the baseline

Puts the model shares of the current window next to `baseline.json`. The computation is the same function as with
`--baseline`, so the same weighting, dedupe and subagent detection. The window is by default as long as that of the
baseline (`window_days`, 14), so that periods of equal length are compared; `--days N` changes that (same check
as with the other commands). `--limit`, `--project`, `--branch`, `--baseline` and `--force` do not go with it
(parser error, exit 2): The baseline covers all projects, a filtered comparison would be skewed.

Without `--json` a table per role (main session, subagents) with a row "total" and one per model family.
JSON, the MCP tool `baseline_compare` delivers the same (input `days`):

| Field | Meaning |
|---|---|
| `status` | `ok`, `no_baseline` (no `baseline.json`) or `invalid_baseline` (file unreadable or incomplete); then only this field is there, the command ends with exit 1 |
| `baseline`, `current` | `generated_at`, `since`, `window_days` of the two windows |
| `roles.main`, `roles.subagent` | `before`, `now` (share of all weighted tokens, 0 to 1, as in the baseline), `diff_pp` (difference in percentage points, rounded to 2 places) and `families` |
| `roles.<role>.families.<family>` | `before`, `now`, `diff_pp` per family; a family that occurs on one side only appears on the other with 0 |

## `mcp`: server for agents

Read-only MCP server on stdio, JSON-RPC 2.0 per line, handwritten with the standard library (an MCP SDK
would need Python 3.10, the installer guarantees only 3.9). Every tool delivers the same JSON as the matching
command:

| Tool | how |
|---|---|
| `budget_status` | `budget --json` |
| `rhythm` | field `rhythm` of `json` |
| `costs` | `costs --json [--days N] [--limit N] [--project PATH] [--branch BRANCH]` |
| `baseline_compare` | `costs --compare-baseline --json [--days N]` |
| `guard_stats` | `guard-stats --json [--days N]` |
| `reserve` | `budget --reserve N --json` or `--reserve-like BRANCH --json` |

`reserve` requires exactly one of `reserve` and `branch`; invalid input comes back as an error (`isError`). `guard_stats` delivers 0 everywhere without starts, `rhythm` also comes without a current state.
`budget_status` and `reserve` renew
the cache `budget.json` like `budget --json` if it is stale; otherwise the server changes nothing. How agents should read it
is in the skill `skills/tokentempo/SKILL.md`, a short version is sent by the server on `initialize`
(`instructions`). What each tool is for, its inputs and examples: [mcp.md](mcp.md). Registration: [installation.md](installation.md).

### `rhythm`: fields

`null` as long as there are neither own measurements nor session logs. Otherwise an object (the rhythm):

| Field | Meaning |
|---|---|
| `matrix` | 7 × 24 numbers, `matrix[weekday][hour]`, Monday = 0, hours in local time |
| `days` | number of calendar days with data the matrix rests on |
| `source` | missing for own measurements; `"logs"` if the rhythm is estimated from the session logs |
| `own_days` | only with `source: "logs"`: calendar days of own measurement so far (0 without any); the estimate gives way once they reach 14 |

Without `source` a cell is the mean rise of the weekly usage in percentage points in that hour (rounded to two decimals), in the
[normal tariff](forecast.md#figures-in-the-normal-tariff) (a rise in an announced period is divided by its factor), averaged
per week over the stored measurements (up to 70 days). This source applies as soon as it covers 14 days;
before that tokentempo takes the estimate from the logs, if there is one. With `source: "logs"` a
cell is the summed activity of that hour in relative units (whole number). Then only cells can be compared with each other,
not with percentage points.

### Field `costs` in `json`

`json` contains under `costs` the compact cost report over the period of the app window with at most 50 entries per list, so
the same object as `costs --json --limit 50` for that period (schema above, with `features_total`/`features_omitted` and
`roles_total`/`roles_omitted` for what the cut leaves out), plus `features_omitted_weighted` and `roles_omitted_weighted`,
the weighted tokens of those left-out rows, which the app needs for its summary row. The period is the current subscription week, from
`week.starts_at` up to now (`basis: "week"`), counted half open (`since <= time < until`): an entry exactly on the start
counts, one second before does not. Without `week` (no measurement, a measurement without a week window, or the reset
has passed and there is no new measurement yet) it is the last 7 days (`basis: "last_7_days"`). `window_days` is the length of the
period in days, a fraction rounded to 3 places (3.5, not only whole days). `since` and `until` are the period in Unix seconds
(`until` is the time of the build), `basis` says which of the two cases applies. `guard_stats` carries the same three
fields over the same period; its other fields are those of `guard-stats`. `costs_previous` and `guard_stats_previous`
are the same two reports over the week before: `[week.starts_at − 7 d, week.starts_at)`, half open, so an entry exactly on
`week.starts_at` counts only in the current week; `window_days` is 7, `until` is `week.starts_at`, `basis` is `"week"`. Without
`week` both are `null`. The logs are read once for both weeks, so `files` and `generated_at` are the same in `costs` and
`costs_previous` after a rebuild of both. It is the report the app window shows in
its sections "Costs" and "Guard", with the same sums (project path, branch, role, model family, tokens, no message text). The
current cost report lives for 15 minutes in `costs-cache.json`, keyed by `since`: it is valid only for the same `since`, so a reset
does not leave sums of the old week under the new period. The previous week is complete and stays valid as long as its `since`
is the same, without an expiry; when only the current report has expired, only its period is read. Each entry also names the
[session log folders](#claude-codes-folder) it was read from (resolved, those that can be listed) and counts for those only,
so a folder that appears, disappears or can be listed again rebuilds both reports. If these folders change while the logs
are read, the report is shown but not saved. A cache of an older form
(one entry without `current` and `previous`, entries without the log folders, or one whose reports lack `features_omitted_weighted` and `roles_omitted_weighted`, i.e. from the time of 5 rows per list) is rebuilt. Within that time `json` does not reread the histories, the costs
then lag by up to 15 minutes. If a report fails (histories or cache not readable or writable, or an invalid period with start not
before end), `"costs": null` appears; an invalid current period leaves the previous week as it is. `json --no-costs` does not build or read the reports at all and always gives
`"costs": null` and `"costs_previous": null`, every other field unchanged and `version` still 2. The app starts every
refresh with it and shows that answer at once. With the costs on and its window visible it then calls `json` beside
it, one at a time, and takes `costs` and `costs_previous` from that answer and nothing else. Measured on a copy of the real data, five runs each: cold cache (both weeks) 3.6 to 6.9 s, median 4.3 s; warm cache 0.08 s per call; output about 116 KB (50 rows per list). On a loaded machine `json` with the costs took up to 62.7 s without a valid cache and 1.6 s with one, so the app gives it 100 s.

**Points per project.** `costs.projects` and `costs_previous.projects` do not come from the cost report but from the
[usage per hour](privacy.md#usage-per-hour) the collector keeps. They are computed at every call that carries the costs,
are not part of `costs-cache.json`, and lag behind by up to one run of the collector. Their tokens therefore need not add
up to `total_weighted`. The points of a week are those measured in its hours, as far as the search for
[detected periods](forecast.md#detected-periods) counts them (the running hour, hours after a full weekly or 5-hour
limit and hours before all logs were there are left out). Each project gets the share of its weighted tokens in these
hours, without fast mode. A detected period and every start or end of a period that the forecast converts cut the week,
and each part is shared out by its own tokens; a part with points but no tokens goes to all in proportion. So the
points of all projects, the left-out ones too, add up to the points measured. It is an estimate: usage on claude.ai and
in the desktop app is spread over all projects, and the split does not weigh models, so projects with much Opus tend to
come out too low ([ADR 0006](adr/0006-reserve-like-estimates-despite-no-model-split.md)). `json --no-costs`
computes none of it.

## `guard-stats`: looking back at the guard

Counts from `guard-log.jsonl` how often the guard did nothing, gave a hint or asked at subagent starts,
per requested model family and per level (`level`) at the start. Window: `--days N` (default 7, at most 35, as long as the
log is kept; fractions allowed, invalid values are a parser error). Without `--json` a short table (language by
the setting `language`), with `--json` the schema below. Reads only `ts`, `decision`, `family` and `level` of every
line, never task text, session or type. The same object is delivered by the MCP tool `guard_stats` (input `days`),
the field `guard_stats` of `json` (over `window_days` up to now, see "Field `costs` in `json`") and the section "Guard" of the app window.

| Field | Meaning |
|---|---|
| `version` | schema, 2 |
| `window_days`, `max_days` | length of the window and largest allowed window (35) |
| `oldest_ts` | time of the oldest counted start in the window (Unix seconds); `null` without a start |
| `starts` | number of starts in the window |
| `decisions` | starts per decision, always all five keys: `none` (nothing), `hint` (hint), `ask` (question), `ask_unattended` (question without a dialog, which went out as a hint), `missing` (field missing in the line) |
| `families` | starts per requested model family (`family`; `unknown` means: model not determinable) |
| `levels` | starts per level in the tightest window at the start (`level`; `unknown` means: budget unknown, `missing`: field missing in the line) |
| `decision_by_family` | decision × family; only decisions with at least one start |
| `since`, `until`, `basis` | only in `json`: the period in Unix seconds and its basis (`week` or `last_7_days`), see "Field `costs` in `json`" |

Lines from the time before the field `decision` count under `missing`, as does a missing value for `family` or
`level`. `missing` and the real `unknown` stay separate. If `decisions.missing` still counts, it comes from lines before the change; after 35 days it is gone.
`family` is the requested family (what the guard saw), not the one the subagent ran in.

The numbers cover only the time since the oldest entry: Until the change the log kept only 7 days and has recorded the
decision only since its introduction. `window_days` is the requested window, not the coverage; the coverage
begins at `oldest_ts`.

## `benchmark`: how well would each rule have hit

The [benchmark](../GLOSSARY.md#benchmark) recomputes on the measured weeks and the session logs how well each rule of the week forecast would have hit at hours 24
to 156, without looking ahead (method: [forecast.md](forecast.md)). Without `--json` a table
(language by the setting `language`) with the error per candidate and forecast day, coverage of the upper edge per
start day (day 0 to 6), error by distance, hint and [jump share](../GLOSSARY.md#jump-share); with `--json` the object below. No
time limit, under a second on real data. The collector writes the same object once a day, and again when the list of
[converted periods](forecast.md#converting-a-finished-detected-period) changes, to `benchmark.json` in the data folder,
numbers only. New fields are optional, a reader ignores the unknown.
Errors and counts treat 100 % as a lower bound and leave out hours already at 100 % ([forecast.md](forecast.md#benchmark-how-well-would-each-rule-have-hit)).
The same holds for the end of a week that stopped. All errors are in the [normal tariff](forecast.md#figures-in-the-normal-tariff).

| Field | Meaning |
|---|---|
| `bench_version` | version of the case formation and error measure, 2; the forecast reads only this version |
| `generated_at` | time of the computation (Unix seconds); the forecast discards files that are more than 48 hours old |
| `periods` | the periods the computation converted with, [announced and detected](forecast.md#converting-a-finished-detected-period) joined into one list without overlap, `{start, end, factor}` (Unix seconds); empty without any. The forecast reads the file only while they equal the ones in use, a missing field counts as empty |
| `by_distance` | per distance `"1"` to `"7"` (whole days between start and target hour, only distances with cases): `e` mean error in points, `n` number of start days; `error_for_day` reads only these two fields, a missing distance means `n` = 0 |
| `candidates` | per candidate `blend`, `share`, `amount`, `linear`, `previous_end`, `mean_end`: `by_day` (6 values, day 1 to 6 = hour ÷ 24, mean error in percent of the end value), `by_week` (reset time as text, mean error of the week) and for `blend`, `share`, `amount`, `linear` additionally `by_day_log` (log weeks only) |
| `coverage_by_day` | 7 values for start day 0 to 6: share of the cases whose measured value was below the upper edge; `null` without cases |
| `skipped` | cases without comparison weeks (blend not computable) |
| `hint` | `null` or `{beta, gain, weeks}`: another β lowers the mean error at the week end over at least 4 measured weeks by more than 2 points |
| `jump_share` | `total` and `by_week`: share of the usage that came in jumps of at least 2 points between two measurements (upper estimate for usage outside Claude Code), counting only hours in the [normal tariff](forecast.md#figures-in-the-normal-tariff); a week without such usage is missing in `by_week`, and `total` is `null` if there is none at all, also without a finished week (the table then shows `-`) |
| `first_day_by_hour` | 24 entries for hour 1 to 24 of the week: `h`, `e` (mean error of the forecast in percent of the end value, `null` without a value), `n` (weeks with a value), `of` (scored weeks); the value of a week is the blend with a floor as in the forecast (without usage no value); the share value applies only without comparable weeks and from 10 % of the week's time (from hour 17). The forecast does not read the field |

```json
{"bench_version": 2, "generated_at": 1796835600,
 "by_distance": {"1": {"e": 1.4, "n": 7}, "2": {"e": 2.9, "n": 6}},
 "candidates": {"blend": {"by_day": [41.0, 17.2], "by_week": {"1796230800": 6.1}}},
 "coverage_by_day": [0.83, 0.9], "skipped": 3, "hint": null,
 "jump_share": {"total": 0.0, "by_week": {"1796230800": 0.0}},
 "periods": [{"start": 1797879600, "end": 1799020800, "factor": 0.5}]}
```

The example shortens the lists. The collector also writes `bench_day` (local day of the last attempt) and
`bench_periods` (the periods of that attempt, same form as `periods`), both set before the run, and runs again as soon
as one of them differs; on an error `bench_error` and with a runtime of more than 5 seconds `bench_slow` (the result is then
discarded) to `collector.json`.

## `collect --forget-names`: remove stored names

`tokentempo collect --forget-names` removes the names of folders, projects, branches, agent roles, skills and MCP
servers from the [usage per hour](privacy.md#usage-per-hour). Rows that then differ in nothing are added up, so the
numbers per hour stay; model, effort, speed, entry point and the plan history stay too. The database file is rebuilt
afterwards, so the names are gone from its bytes. The reports in `costs-cache.json` are removed too,
because they hold project, branch and role names. The time of the removal takes their place, so that a report that was
being read meanwhile is shown but not saved. The next `json` with costs builds the file again from the session logs of
Claude Code, with the names in them. Temporary files (`.tmp-*`) that a killed write left in the data folder are
deleted once they are older than a minute. It does not collect anything. It does not go together with `--force`.

The names are overwritten in the file together with the deletion, and the rebuild also removes what earlier changes
left in free pages. It needs room for a second version of the file; if it fails, the exit code is 1, `names_stored`
stays `true` and running the command again finishes it.

A damaged history is [restored](#restoring-the-history) first. If that restore is still due (the history is damaged,
or has never finished a collection while its copy has), the exit code is 1 and nothing is removed, neither the copy
nor `costs-cache.json`. If the history gets lost or damaged while the command runs, the copy stays too. Afterwards the
copy of the history is written again without names, and `history-damaged.sqlite3` and the leftovers of interrupted
copies are deleted; without a history, the copy goes too. One exception: after a restart without a usable copy,
`history-damaged.sqlite3` is the only source of the earlier percentages and stays. The names are then removed everywhere
else, the exit code is 1 and `names_stored` stays `true` until you have deleted that file and run the command again;
`sqlite3 history-damaged.sqlite3 .recover` can often save its values before. If the new copy cannot be written, the old one is deleted
and the exit code is 1.

One line of text in the language of the setting `language`. Exit code 0 when the names are removed or there is no
history yet. Exit code 1, with nothing changed, while the setting `collect_names` is on (the names would come back:
run `tokentempo config collect_names off` first) or while the logs are being read and the lock stays taken for a
second. Exit code 1 also, as above, while a restore is due, and when the database reports an error or
`costs-cache.json` cannot be deleted; run the command again then.

## `setup` and `teardown`: install and remove

`tokentempo setup` installs for the logged-in user, `tokentempo teardown` takes it back. `install.sh` and `uninstall.sh` in the clone call them. Both print one line per step and write only inside the user's account. Every step looks at the state first and writes only on a real change, so a second run with the same switches writes nothing.

`setup` takes its core from an [origin](../GLOSSARY.md#origin): `--origin PATH` (a folder with `src/cli.py`), otherwise the place the running core lives in, otherwise the origin recorded in `install.json`. Under Homebrew that is `<prefix>/opt/tokentempo/libexec`; a path inside the Cellar is mapped to `opt/` so that `brew upgrade` does not invalidate it. An origin and a Python are taken only if they belong to the user or to root and no one else can write them; otherwise the line reads `failed (origin not trusted: <path>)`. A Python that is a link is judged twice: where it points and as written (the link itself and the folders it sits in), because the wrapper keeps the link, and the shell scripts apply the same rule to the link and its folder. The check covers every file and folder that `setup` copies (`src/`, `skills/`, and a built `TokenTempo.app`), not only the Python files. The origin counts as Homebrew only if `<prefix>/opt/tokentempo` has a `<prefix>/Cellar` folder next to it, so a clone that sits in a folder called `opt` stays a clone.

| Switch of `setup` | Effect |
|---|---|
| `--origin PATH` | copy the core from this folder; a change from the recorded origin first prints `origin changed: clone → homebrew` (or the reverse) |
| `--no-statusline` | leave `~/.claude/settings.json` alone |
| `--guard` | add the PreToolUse hook for `Agent` (the [guard](../GLOSSARY.md#guard)); an equivalent hook that is already there stays. The permission for `budget --json` is not written ([installation.md](installation.md)) |
| `--mcp` | register the MCP server with `claude mcp add --scope user`; it gives every connected agent the project paths of your projects, and `setup` says so. Without `claude` on the `PATH` the step is skipped with the command as a hint. If `mcpServers.tokentempo` already holds an entry that is not this installation's, `setup` leaves it (`mcp: kept (not ours)`) and adds a line with its `command` and `args` (never `env`) and the way to switch: `claude mcp remove --scope user tokentempo`, then `tokentempo setup --mcp` |
| `--skill-link` | link `~/.claude/skills/tokentempo` to the skill in the copy |
| `--replace-collector` | replace the collector job that another installation loaded under the same label; without it `setup` leaves that job loaded and prints `collector: kept (not ours)` with the path of its plist (its own plist is written all the same, unless the job was loaded from that very file: the same `HOME` with another data folder) |
| `--core-only` | only replace the program files and `install.json` (what `app/build.sh` runs); a statusline from before `setup` is still taken over by the next full run |
| `--dry-run` | show what would change; writes nothing, takes no lock, creates no folder |

The steps, in order: Python and origin, the copy of the core (`app/` in the data folder), `install.json` and the wrapper `bin/tokentempo`, the LaunchAgent of the collector, the line `history` (`setup` reads no logs: it says `unchanged` when `session_history.json` is there, else that the first run of the collector builds it in the background, or names `tokentempo bootstrap` if the collector could not be scheduled), the statusline, the hook, the MCP entry, the skill link, and the app (`~/Applications/TokenTempo.app`, only if the origin holds a built bundle). If one of the first three fails, `setup` stops: everything after them depends on the wrapper. The later steps are independent; a failed one does not stop the others, and the next run catches it up. There is no automatic rollback. [Claude Code's folder](#claude-codes-folder) is noted in `install.json` when `CLAUDE_CONFIG_DIR` is set, also with `--core-only`. `setup.lock` in the data folder keeps two runs apart; a second one that does not get it within a second ends with `failed (another setup is running)`.

While the setting `collect_names` is on, the output of `setup` ends with one line that names of projects and branches are stored for up to 400 days and how to switch that off.

`teardown` takes back, in this order: the app and its login item (the app unregisters itself, 5 s limit, otherwise a hint that names "System Settings"), the statusline (an earlier statusline comes back), the hook, the MCP entry, the skill link, the LaunchAgent (a job loaded from another plist or starting another program stays loaded: `collector: kept (not ours)` with its path; only the own plist goes, and not even that if the job was loaded from it), and last `app/`, `bin/` and `install.json`. If the statusline, hook, MCP entry, skill link or collector cleanup ends with `failed`, the last three stay and a line `teardown: kept (...)` says why; the exit code is 1, and a second `teardown` tries again. For Claude Code settings, MCP and the skill link, it checks ownership against `wrote` in `install.json`. A statusline or hook must match the recorded command exactly. For a legacy installation without a record, a statusline calling the current wrapper counts as owned. If the first setup stopped early, teardown can also remove the exact command captured in `legacy_statusline`. Foreign entries are normally reported as `kept (not ours)`. If an unowned or edited statusline still calls this installation's wrapper, teardown reports an error and keeps the wrapper and install record. Remove the entry or restore the command recorded by setup before retrying. This also applies to `--purge` and is reported in `--dry-run`. It also removes what an interrupted copy or app swap left (`app.new-*`, `app.old-*` beside the copy; with `--purge` also `TokenTempo.app.new-*` and `.old-*` beside the app), as `setup` does on its next run; `--dry-run` only lists them. The usage history stays. `--purge` also deletes the data folder, `~/Applications/TokenTempo.app` and the app's own data, and refuses (`data: failed`, nothing removed) when the data folder is the home folder, a parent of it or `/`, or when it holds neither `install.json` nor the usage history (`history.sqlite3`, `session_history.json`), as with `TOKENTEMPO_HOME` pointing at a folder of something else. `teardown` runs from the copy, so it works after `brew uninstall`.

Output: one line per step, `label: status` or `label: status (reason)`; where the line names a path, the path comes before the status. Example of `setup --dry-run` in an empty home:

```text
python: /opt/homebrew/bin/python3 ok
origin: <clone> ok
copy: <data folder>/app would write
wrapper: <data folder>/bin/tokentempo would write
record: <data folder>/install.json would write
collector: would write
history: skipped (the first run of the collector builds it in the background)
statusline: would write
app: skipped (no app built)
Names of projects and branches are stored for up to 400 days. To switch this off: tokentempo config collect_names off
```

| Status | Meaning |
|---|---|
| `ok` | done |
| `unchanged` | already as wanted, nothing written |
| `skipped (<reason>)` | not done on purpose, for example `skipped (--no-statusline)` or `skipped (no app built)` |
| `warning (<reason>)` | done without effect on the exit code; goes to stderr |
| `kept (not ours)` | `teardown` only: an entry that `setup` did not write |
| `failed (<reason>)` | not done; goes to stderr |
| `would write`, `would replace`, `would remove` | `--dry-run` instead of `ok` |

Exit code 0 when no line is `failed` (also with `skipped`, `warning` and `kept`), otherwise 1. An unknown option ends with 2.

### `install.json`

`setup` writes it in the data folder, atomically and only when its content changes (`installed_at` is the time of the last real change):

| Field | Content |
|---|---|
| `version` | version of the file, `1` |
| `origin` | `clone` or `homebrew` (`homebrew` when `origin_path` lies under `<prefix>/opt/tokentempo/` and `<prefix>/Cellar` is a folder) |
| `origin_path` | the origin folder |
| `python` | the Python the wrapper starts first |
| `installed_at` | epoch seconds |
| `claude_config_dir` | [Claude Code's folder](#claude-codes-folder) as an absolute path, only once `setup` ran with `CLAUDE_CONFIG_DIR` |
| `wrote` | what `setup` itself created or replaced, so that `teardown` takes back no more than that: `statusline` and `hook` (the exact command), `mcp` (`true`), `skill_link` (the target of the link) |
| `statusline_pending` | `true` while the first setup has yet to resolve legacy statusline ownership, for example after `--core-only` or a failed statusline step. Setup removes both migration fields once it resolves ownership |
| `legacy_statusline` | The exact legacy command found at the start of the first setup, an empty string when no matching command was found, or `null` if settings could not be read. Pending teardown uses an exact match to the recorded command. If the settings were unreadable, a regular setup can retry the migration after they are repaired |

The wrapper starts the core from the Homebrew origin while its folder exists, otherwise the copy in the data folder; for an origin `clone` it starts only the copy. The field `core_version` in `json` is the version of the core that runs.

## `metering`: own entries

`tokentempo metering` lists, in local time, the announced periods, your own entries and the detected periods. A
detected period says whether it is counted in the forecast, and if not why. The factor says how much usage counts
against normal (0.5: half). Exit code 0, also when `metering.json` cannot be read; the list says so then.

`tokentempo metering add --from TIME [--to TIME] --factor F` adds an entry of your own, `--ignore` instead of
`--factor` only switches off the report of detected periods between the two times. `tokentempo metering remove
--from TIME` removes the entry that begins at that time. What the entries do is in
[forecast.md](forecast.md#own-entries).

- **Time:** `2027-02-03T14:00`, the minutes and the time of day may be left out. Local time unless it names an offset
  (`+01:00`, `Z`). Rounded to the nearest full hour. Of an hour that comes twice at the end of summer time the earlier
  one is meant (the later one takes its offset), a skipped hour moves on by one.
- **Factor:** 0.05 to 20, with a point or a comma.
- **Refused,** with one line of text and exit code 1, the file left as it is: a time that cannot be read or lies
  outside 2000 to 2099, a factor out of range or missing, an end not after the start, two entries with an end that
  overlap, a start that another entry has already, `--ignore` without `--to` or together with `--factor`, lasting
  entries that together would leave 0.05 to 20, no entry with the start to remove, a `metering.json` that cannot be
  read (it is never written over), and another call changing the entries for more than a second.
- **At once:** the forecast reads the entry from then on, the search over the stored usage runs again and
  `budget.json` is written. If the search cannot run now, the output says that it takes the entry into account with the
  next collection; the entry is saved all the same.

The file `metering.json` in the data folder is
`{"version": 1, "periods": [{"start": 1801659600, "end": null, "factor": 4.0}]}`, times in Unix seconds and full
hours; an entry that only switches the report off has `"ignore": true` instead of `factor`. If anything in it is wrong,
none of its entries counts, and `doctor` warns.

### Claude Code's folder

The app, launchd and other terminals see `CLAUDE_CONFIG_DIR` not at all or with another value, so `setup` notes it in `install.json` ([ADR 0031](adr/0031-claude-codes-folder-comes-from-setup-not-from-the-caller.md)):

- **Which folder:** the noted one, else `CLAUDE_CONFIG_DIR`, else `~/.claude`. That holds for collecting, `costs`, `json`, the MCP server, `doctor` and `teardown`. The [guard](#guard-guard-for-subagents) keeps to the variable of its own session.
- **`setup`** itself takes the variable first, then the noted folder, so it can change it. A run without the variable keeps the noted folder and writes its entries there. To go back to the default: `CLAUDE_CONFIG_DIR=~/.claude tokentempo setup`.
- **The MCP entry:** with `CLAUDE_CONFIG_DIR` set, even to `~/.claude`, Claude Code reads only `.claude.json` inside that folder, without it only `~/.claude.json`. `setup --mcp` and `doctor` use the one file your sessions read: the one in the folder if it is not `~/.claude`, or if the variable of the running command names `~/.claude` and `~/.claude/.claude.json` exists; else the one in the home. `teardown` removes the entry of `setup` from both files.
- **Session logs** are read from `projects` in this folder and, as before, in `~/.claude` and `~/.config/claude`. A folder that the last successful run did not read has all logs read again, by the next run without a time limit.
- **Out of reach:** while the noted folder, or its `projects`, cannot be listed (missing, or macOS refuses a background process an external drive), collecting reads and writes nothing and the mark of the last success stays.

## `doctor`: checking the setup

Checks whether everything is wired up that the budget for agents needs, and writes nothing (at most it creates, like every command, the empty data folder). Per item it shows ok, warning or
error, and for warning and error a sentence on what to do. Exit code 0 for ok and warnings, 1 for at least one
error. Without `--json` a table (language by the setting `language`), with `--json` an object with `version`,
`status` (the worst value) and `checks` (per item `id`, `status`, `code`, `message`, for warning and error `fix`). If an item cannot read its files (permissions, unusable content), it is on error with `code` `unreadable` and a general text without the file's contents; the other items continue.

| `id` | Checked | Error | Warning |
|---|---|---|---|
| `hook` | `hooks.PreToolUse` in `settings.json` has an entry with the matcher `Agent` that calls `tokentempo guard` with the path of the installed program (a matcher `*` does not count) | `settings.json` missing or unreadable, hook entered but program missing or not executable | no such hook (the guard is optional), hook calls another path |
| `permission` | `permissions.allow` contains `budget --json` of the program | | missing |
| `mcp` | `mcpServers.tokentempo` in the `.claude.json` your sessions read (scope `user` or `project`, see [Claude Code's folder](#claude-codes-folder)) | | not registered |
| `guard` | `agent_guard_enabled` | | off (intended, hence no error message) |
| `budget` | `budget.json` present and fresh (`stale_after_minutes`) | | missing or stale |
| `statusline` | `statusLine.command` is the statusline of this install, recognised as `setup` does (the wrapper of this data folder, exactly the command `setup` wrote, or a wrapper of another place); a foreign command that only contains the word `tokentempo` does not count. A chained earlier statusline is in `config.json` | | does not call it |
| `skill` | `skills/tokentempo` in the Claude folder is a valid link (also one to the copy in the data folder, `setup --skill-link`) | | missing or points nowhere |
| `retention` | `cleanupPeriodDays` in `settings.json` is a whole number of at least 84 (`HISTORY_WEEKS` times 7, the 12 weeks the cold start reads) | | `missing` (no entry or no valid number: Claude Code deletes after 30 days, the cold start sees about 4 of 12 weeks), `short` (below 84; the detail has `days` and `weeks`). The fix names `"cleanupPeriodDays": 90` and says that deleted logs do not come back |
| `history` | `history.sqlite3` is not damaged, the hourly values from the logs (`session_history.json`) are there and at most a day old, and `bootstrap_error` in `collector.json` is not set | | `damaged` (SQLite's quick check, read only, finds the file broken; a locked file or one without permission is not damaged; the next run of the collector [restores it](#restoring-the-history)), `failed` (`bootstrap_error` is set; the next successful run removes it; the cause is in `collector.json` and `logs/collector.log`, not in the output), `missing` (no `session_history.json`: the first run has not finished, or there are no session logs), `stale` (written more than 24 hours ago), `restarted` (within seven days the history was started anew without a usable copy: earlier percentages are missing), `restored` (within seven days it was restored from the copy), `no_copy` (the history was collected, but its copy is missing or more than a day old). The first that applies counts, in the order `damaged`, `failed`, `missing`, `stale`, `restarted`, `restored`, `no_copy` |
| `metering` | `metering.json` is missing or readable and valid | | `invalid`: it cannot be read or something in it is wrong, so none of its entries counts |
| `config` | `config.json` is missing or usable; only key names appear in the output, never a value | | `damaged` (no JSON, with line and column: the defaults apply and no names are stored), `no_object` (empty or no JSON object, same effect), `invalid` (a known setting has a value that is dropped, also an unknown `bar_mode` or `language`: its default applies, `collect_names` counts as off), `typo` (an unknown key very like a setting; other unknown keys, such as abolished settings, are not reported). The first that applies counts, in this order. A file without read rights, no UTF-8, a folder or a link into nowhere ends as `unreadable` |
| `install` | `install.json` in the data folder, the origin it names and the core the wrapper starts | `no_python` (none of the Python candidates in the wrapper is executable) | `missing` (no record, run `tokentempo setup` once), `wrapper_missing` (the wrapper `bin/tokentempo` in the data folder is gone or not executable: the statusline shows nothing; the text names its path), `origin_removed` (the Homebrew origin is gone and the copy runs; the hint names the full path of `teardown`), `copy_stale` (the fallback copy differs from the Homebrew origin), `app_outdated` (the app's version differs from the core's), `python_missing` (the Python remembered in `install.json` is gone; the wrapper takes the next candidate, named in the text). The wrapper's Python is read from its `for PY in` line and named in the text of `ok`; a wrapper without that line (before 0.2.0) says nothing about Python. Order when several apply: `wrapper_missing`, `no_python`, `origin_removed`, `copy_stale`, `python_missing`, `app_outdated` |
| `log` | time of the last entry in `guard-log.jsonl` | | hook entered and guard on, but no entry since the last change of `settings.json` |
| `config_dir` | [Claude Code's folder](#claude-codes-folder): the noted one can be listed, and `CLAUDE_CONFIG_DIR` of this session names the same (compared as resolved paths) | | `unreachable` (the noted folder or its `projects` cannot be listed), `differs` (the variable names another folder), `unrecorded` (the variable is set and nothing is noted) |

`~/.claude` stands for [Claude Code's folder](#claude-codes-folder). The warning for the log means: A newly entered
hook takes effect only in newly started Claude Code sessions; a session that ran before starts subagents without the guard.

## `guard`: guard for subagents

Reads the hook JSON from Claude Code (PreToolUse, tool `Agent`) from stdin and prints nothing, a hint
(`additionalContext`) or a question (`permissionDecision: ask`). It never sets a model and never
forbids. Every error ends silently with exit 0, also a broken installation.

| Level in the tightest window | Effect |
|---|---|
| unknown, week still too early, or `agent_guard_enabled` off | nothing (in an early week only a reached limit counts) |
| forecast ≥ 90 %, not tight | hint |
| tight and (expensive model or `agent_parallel_threshold` subagents already running) | question |
| tight, otherwise | hint |
| a window at the limit | question with a reason |

**Expensive model:** every determined family except `haiku` and `sonnet`, so `opus`, `fable` and `other` (a foreign
or new model ID). If the model cannot be determined (`unknown`), only the limit and the number of parallel runs take effect.
The guard deliberately does not depend on `decision_allowed`: It follows the tighter window, and a
reached limit or a tight level asks even with low confidence.

Without a dialog (`claude -p`) the question becomes a hint with the request to ask before the start.

**Model of the start:** `model` in the call, otherwise `model:` from the role file (first `.claude/agents/<type>.md` in the
project folder from `CLAUDE_PROJECT_DIR`, then `~/.claude/agents/<type>.md`), otherwise built-in types (`Explore` = Haiku; `general-purpose`, `Plan`,
`claude-code-guide` inherit). Inheriting means: model of the main session, last entry in the transcript except
`<synthetic>`. If it stays open (such as plugin types), only the limit and parallel runs take effect.

**Running subagents:** `subagents/agent-*.meta.json` of the session without `finished: true` whose transcript was written in the
last 10 minutes, plus starts from `guard-log.jsonl` of the last 60 seconds without
`meta.json`. Counting, deciding and appending run in one section under a file lock, so that parallel starts
in one message see each other; the line of a start comes into being only with the decision and carries it as `decision`.
`guard-log.jsonl` keeps 35 days (time, session, `toolUseId`, type, model, family, `level`, factor, decision).

### Measured for the guard

Claude Code 2.1.333, 30 Nov 2026, one run per row with a test hook in a throwaway directory.

| Question | Result |
|---|---|
| `ask` with `bypassPermissions`, interactive | dialog appears with the reason ("Hook PreToolUse:Agent requires confirmation …"), options Yes / Yes and don't ask again / No |
| `ask` in `claude -p` (also with `bypassPermissions`) | no dialog, the start is rejected; the model sees the reason |
| Detectable without a dialog? | hook environment: `CLAUDE_CODE_SESSION_ATTENDED=0` and `CLAUDE_CODE_ENTRYPOINT=sdk-cli` in `claude -p`, interactive `1` and `cli`. The guard checks `CLAUDE_CODE_SESSION_ATTENDED` |
| `additionalContext` from PreToolUse | reaches the model, the agent starts normally |
| Project role file before user role file | the project file wins: `.claude/agents/locate.md` in the project covered `~/.claude/agents/locate.md` (answer and model from the project file) |
| Environment without the `Agent` event | follows from the hook, not a run of its own: an environment that passes on no PreToolUse event for the `Agent` tool runs without the guard. If it passes the event without the model, the model counts as unknown: then only the limit and the number of parallel runs take effect |
