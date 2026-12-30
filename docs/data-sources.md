# Data sources

## Order

Principle: **local first, network only as a rare last resort, no duplicate queries.**

| Rank | Source | When | Network | Precision |
|---|---|---|---|---|
| 1 | **Claude Code statusline** (`rate_limits` in the statusline JSON) | after every answer of a Claude Code session | no (Claude Code delivers the values anyway) | whole percent, runs about 1 point behind |
| 2 | **Cache of other statusline scripts** (docking point, list empty by default) | on every collector run (every 15 min), only if the file is younger than 30 min | no, only reads a file | decimals, as current as the other script |
| 3 | **Usage endpoint** (opt-in, `api_fallback`) | when 1 and 2 delivered nothing; as a 15-minute cross-check only if there is no fresh cache (2) | yes | decimals |
| 4 | **Last known value** | always | no | shown with its age |

### Who wins on a conflict?

- **Same window** (reset time ±15 min): the **higher** value. Usage only rises within a window; lower values come from idle sessions or rounding.
- **New window** (reset time differs by more than 15 min): the **newer** value, even if it is lower.
- **Expired window** (reset time not in the future): discarded on reading, whichever source it comes from. If no window is left, the reading counts as one without limits and the stored value stays.
- **Big drop** (≥ 10 points, same reset time, e.g. an early reset): counts only once a second report confirms it ≥ 60 s later.
- The source shown is the report that arrived last.

### Why 44 instead of 45?

On 29 Nov the statusline showed 44 %, `/usage` (still a fallback at the time) and the endpoint 45 % (the endpoint with decimals, e.g. 45.2). The statusline values are whole numbers and lag a little. With rank 2 tokentempo takes the more precise value from the cache without querying itself.

The percentages apply to the **whole account**, so also to usage in claude.ai and the desktop app. Only how current they are depends on whether Claude Code is used.

## Statusline

The statusline is the main source.

- After every answer Claude Code hands a JSON to the configured statusline command. In it: `rate_limits.five_hour` and `rate_limits.seven_day` with `used_percentage` and `resets_at` (Unix seconds).
- Only for Pro/Max/Ultra subscriptions and only after the first answer of a session.
- An existing statusline is kept: tokentempo processes the JSON and passes it on to the old command (chaining, `chain_statusline_command`).
- It writes only on a change or after 5 minutes at the latest.

### Several sessions

Every Claude Code session reports the values from its own last answer. A session that has been idle for a while therefore sends older, lower values. Rule (taken as an idea from Pace): **Within a window usage only rises.** A lower value with the same reset time (±15 min) is ignored. A window whose reset time has already passed is not taken over either: an idle session that still reports the old week cannot overwrite the new one. A drop of 10 points or more (early reset) counts only once a second report at least 60 seconds later confirms it.

## Rank 2: cache of other scripts

- Docking point: If another statusline already queries the usage endpoint and stores the answer in a file, you enter that file in `shared_caches` (`tokentempo config shared_caches <path>`, several paths separated by commas). The default is the empty list. tokentempo only reads, never writes.
- The raw answer of the usage endpoint is expected as JSON: per window `five_hour` and `seven_day` with `utilization` and `resets_at`.
  Other fields of the answer are ignored. `utilization` is the percentage, `resets_at` an ISO 8601 time or Unix seconds. A minimal file:

  ```json
  {
    "five_hour": {"utilization": 12.5, "resets_at": "2026-12-21T14:00:00Z"},
    "seven_day": {"utilization": 45.2, "resets_at": "2026-12-23T17:00:00Z"}
  }
  ```

- The measurement time is the file's modification time. Files older than `stale_after_minutes` (30 min) and unknown content are ignored; windows that have already expired are dropped like for every source. With several files the freshest wins.
- Check: after the next collector run (or `tokentempo collect --force`), `tokentempo json` shows `"source": "shared-cache"` under `snapshot`. The source shown is the report that arrived last, so the next statusline report shows `statusline` again.
- Note: Some scripts also reset the modification time when the query failed (`touch`). The cache then looks fresher than it is; because of the "higher value wins" rule this does no harm.

## Rank 3: usage endpoint (off)

- Header `anthropic-beta: oauth-2025-04-20`, token from the Keychain entry `Claude Code-credentials`.
- The token is never refreshed; if it has expired, tokentempo waits until Claude Code refreshes it.
- On HTTP 429 a pause of at least 60 minutes.
- Cross-check (`api_crosscheck`, on when `api_fallback` is on): also query every 15 min with a fresh statusline, so that the more precise value counts. Does not apply as long as a fresh cache (rank 2) is there.

## Collector (launchd)

- `io.github.muellerei.tokentempo.collector`, every 15 minutes, with its own pause on errors (doubled up to 240 min).
- Reads the caches first (rank 2). Queries nothing on the network if the statusline or the cache is fresh (< 30 min) or the Mac has been unused for more than 30 minutes.
- Adds the [usage per hour](#usage-per-hour) from the session logs and writes the hourly values of the [cold start](../GLOSSARY.md#cold-start) from it.
- Computes the [benchmark](../GLOSSARY.md#benchmark) (`benchmark.json`, [cli.md](cli.md)) once a day, and again when the list of [converted periods](forecast.md#converting-a-finished-detected-period) changes (an update, the settings `announced_periods` and `detected_periods`, or a detected period that ended). The daily run follows every collector run except "waiting"; a change found while collecting is computed right after it. The file counts only for the list it was computed with. An error or a run of over 5 seconds does not hold up the collector.

## Usage per hour

The same reader again: after every collector run, also after "waiting", `usagehours.py` adds the hours since the last
success to `history.sqlite3`, at most once per hour. The first run goes back as far as the logs do, at most 400 days,
and so does a run that finds a log folder the last success did not read. The folders are those of
[Claude Code's folder](cli.md#claude-codes-folder); while the noted one cannot be listed, the run waits.
Afterwards `session_history.json` is written from these rows: the weighted sum of every hour of the last 12 weeks.
A token count that is not a number between 0 and 10⁹ leaves out its response, for every reader of the logs. Stored
fields and retention: [privacy.md](privacy.md#usage-per-hour).

## Costs per feature and role (`costs`)

The same source as the cold start: the session logs, through `sessionlogs.unique_usage` (period, weighting with
cache reads at 0.1, without `<synthetic>`, dedupe over `message.id` and `requestId`). `costs.report` sums per `cwd` and
`gitBranch`, split by model family and main session versus subagent (`isSidechain` or the path `subagents/`).
For a subagent's role two more sources come in: `agent-<id>.meta.json` next to its transcript
(`agentType`, `toolUseId`) and `guard-log.jsonl` (`subagent_type`, `family`, `level`, `factor`, linked through `toolUseId`; the log keeps 35 days). Message
and task text stay unread. Fields and output: [cli.md](cli.md).

Only the app window shows the costs, and only with "Show costs" in the settings of the app (default off). Every
refresh of the app reads `json --no-costs` (the costs part stays `null`). With the setting on and the window visible,
`json` follows on its own and brings the costs; a hidden window does not run it, and showing the window does.

`budget --reserve-like` uses the same report and in addition `session_history.json` (hourly activity of the
last 12 weeks, same weighting) to calibrate the typical week. The ratio of percent per activity ([`k`](../GLOSSARY.md#k))
comes from the measured hours of finished weeks, from the current week only without such weeks.

## Usage outside Claude Code

The session logs see only Claude Code, the limit also counts claude.ai and the desktop app. The benchmark
therefore reports `jump_share` (the [jump share](../GLOSSARY.md#jump-share)), an upper estimate of the usage outside Claude Code. A long turn with many subagents or a switch
between cache and statusline can also count as a jump. Hours of an [announced period](../GLOSSARY.md#announced-period)
are left out, and without any other usage there is no share (`null`). There is no table of observation periods, because
every pause ends with a small increase. The last value of a week counts as its week end, even if it came long before
the reset (a value is stored only on a change, a gap means "no change seen").

## Limits

- Anyone who never uses Claude Code gets no fresh values and no cold start. On a release, Claude Code is named as a prerequisite.
- The code area of the Claude desktop app does not trigger the statusline: it runs Claude Code without its terminal interface (checked December 2026). Its sessions do appear in the session logs. Anyone who uses Claude Code only there gets fresh percentages only through the usage endpoint.
- The claude.ai endpoint with a session cookie was deliberately rejected (privacy, configuration).
- The billing date exists only under claude.ai → Settings → Billing, not through an interface.
