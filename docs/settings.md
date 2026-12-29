# Settings

## In the app (gear ⚙︎ to the right of "Weekly limit", `⌘,`, the "TokenTempo" menu or the menu bar menu)

| Setting | Values | Default |
|---|---|---|
| Menu bar: symbol | on/off | on |
| Menu bar: direction arrow, usage, forecast, 5-hour value | each on/off | on |
| Values in the menu bar | always / only when action is needed | always |
| Click on the menu bar item | show and hide the window / open menu | window |
| Hide the window on a click elsewhere or Esc (on: it hides; off: it stays until you hide it; either way it keeps its size and place) | on/off | on |
| Badge on the Dock icon | off / only when action is needed / arrow only / arrow and percent | arrow only |
| Launch at login | on/off | on (at the first start) |
| Show guard (section "Guard") | on/off | off |
| Show costs (section "Costs"; off, the app does not calculate the costs at all) | on/off | off |
| Detect when a percent brings more or less (setting `detected_periods` of the core) | on/off | on |
| Store names of projects and branches (setting `collect_names` of the core) | on/off | on |
| Use the unofficial usage endpoint as fallback | on/off | off |
| Language | automatic / German / English | automatic |

> **Note on terms of service:** Anthropic does not allow subscription tokens to be used by third-party tools. The
> usage endpoint behind the switch "Use the unofficial usage endpoint as fallback" (`api_fallback`) only reads usage numbers and does not
> run any model requests, but whoever switches it on bears the risk for their own account. The endpoint is
> unofficial, off by default and can change without notice. Details: [data sources](data-sources.md#rank-3-usage-endpoint-off).

The app stores display options in the interface's own storage (the app's WebKit `localStorage`, not in the core's data folder; an earlier Claude artifact had a different storage, its settings do not apply). "Launch at login" shows and changes the system's login item and is not in the app's storage. The data source switch, the language and the two switches under "Analysis" go to the core (`config.json`); the two show the state `json` reports, take effect at once in the open window, and are absent with a core older than the app. Whether the section "What one percent buys" is open is stored in the app. The language (setting `language`) changes the app, the statusline and the command line together and takes effect at once in the open app. A core older than the app names no language; the switch is then off and the dialog says to reinstall the core.

The dialog also shows: state of the menu bar item, a preview of the menu bar item, the icon in front of the title as the menu bar draws it (it changes immediately with every checkbox), app version.

## In the core (`tokentempo config KEY VALUE`)

File: `~/Library/Application Support/tokentempo/config.json`

`tokentempo config` changes the one key you name and leaves everything else in the file as it is, also keys this version
does not know. A file that cannot be used (no JSON, no JSON object, empty, no rights, not UTF-8) makes it refuse with
exit code 1 and change nothing; until it is corrected the defaults apply. `tokentempo doctor` (check `config`) names the
line and column, values that are dropped and keys that look misspelled.

| Key | Meaning | Default |
|---|---|---|
| `api_fallback` | unofficial usage endpoint, the same switch as in the app (see the note on terms of service above) | `false` |
| `api_crosscheck` | with `api_fallback`: compare every 15 min, also with a fresh statusline (does not apply with a fresh cache) | `true` |
| `shared_caches` | cache files of other statusline scripts, which are only read | `[]` (empty) |
| `stale_after_minutes` | when statusline data counts as stale | `30` |
| `idle_pause_minutes` | no queries while the Mac has been unused for this long | `30` |
| `poll_base_minutes` / `poll_max_minutes` | beat and maximum pause of the collector | `15` / `240` |
| `bar_mode` | statusline: `compact` (usage and forecast) or `full` (week with elapsed time); any other value in the file counts as `compact` | `compact` |
| `language` | `auto`, `de`, `en`. `auto` takes the first language of the macOS list of preferred languages that is German or English, else `LC_ALL` or `LANG`, else English | `auto` |
| `chain_statusline_command` | previous statusline that keeps being shown | set by the installer |
| `agent_guard_enabled` | guard for subagents on/off, without touching `settings.json` | `true` |
| `agent_parallel_threshold` | from this many running subagents the guard asks when the budget is tight | `2` |
| `agent_min_confidence` | below this [confidence](../GLOSSARY.md#confidence) (0 to 1) the budget does not influence the model choice | `0.5` |
| `agent_max_accuracy_error` | upgrade only if the [accuracy](../GLOSSARY.md#accuracy) (`accuracy`) is at most this many percentage points (0 to 100) | `10.0` |
| `statusline_warning` | warning segment in the Claude Code statusline when things get tight | `true` |
| `collect_names` | keep names of folders, projects, branches, agent roles, skills and MCP servers in the [usage per hour](privacy.md#usage-per-hour) | `true` |
| `announced_periods` | count Anthropic's [announced usage periods](forecast.md#announced-periods), all of them or none | `true` |
| `detected_periods` | look for [detected periods](forecast.md#detected-periods), in which a percent brought more or fewer tokens than usual, and convert finished ones that brought more in the forecast | `true` |

`tokentempo config` takes what `config.json` takes: a switch is `on` or `off` (also `true`/`false`, `yes`/`no`,
`1`/`0`, in any case), numbers stay within their range, `bar_mode` and `language` are one of the values above. Anything
else ends with exit code 1 and changes nothing; in `config.json` the default applies then. Lists are given
comma-separated, `none` empties them. The exception is `collect_names`: if `config.json` cannot be read, is not a
JSON object, or has something other than `true` or `false` there, it counts as `false`, so that no names are stored
against your choice.

With `collect_names` off, every hour written from then on has no names; the numbers are collected as before. Names
already stored stay until they age out. `tokentempo collect --forget-names` removes them ([cli.md](cli.md#collect---forget-names-remove-stored-names)).
The Mac app does the same with the button "Remove stored names" under the switch "Store names of projects and branches",
shown while that switch is off and names are stored; it asks before it removes them.

`statusline_warning` controls the statusline warning (see [features.md](features.md)), the `agent_*` switches
the guard (see [cli.md](cli.md), section `guard`). `agent_guard_enabled` is the guard's emergency off, without touching
`settings.json`; it also decides whether the warning says "brake on" or only "tight".

Switch `announced_periods` off when an announced period does not apply to your account or runs differently there:
`tokentempo config announced_periods off`. It switches off all periods of the list at once, past and coming, and
tokentempo then computes as if the list were empty. `on` brings them back. The change takes effect at once, in
`budget.json` too; only the level there keeps its usual hysteresis. The daily [benchmark](forecast.md#benchmark-how-well-would-each-rule-have-hit)
of the other list is ignored right away, and until the next run of the collector that is not waiting, the built-in
error table applies.

To correct single periods instead of switching all of them off, or to tell tokentempo about a change of your plan, add
[own entries](forecast.md#own-entries) with `tokentempo metering add`.

Example:

```bash
"$HOME/Library/Application Support/tokentempo/bin/tokentempo" config api_fallback off
```
