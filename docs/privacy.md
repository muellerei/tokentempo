# Privacy and data thrift

## Principles

- **Everything stays local.** tokentempo sends no data anywhere, has no analytics and no account.
- **No content.** From the Claude Code histories only timestamps, token counts, model ID, git branch (`gitBranch`), the marker for subagents (`isSidechain`), the working directory (`cwd`) and the further counters and labels listed under [Usage per hour](#usage-per-hour) are read, never message text. Next to subagent transcripts only `agentType` and `toolUseId` are read from `meta.json`, never the task text (`description`). From `guard-log.jsonl` `costs` reads only `toolUseId`, type, requested family, level and factor. `tokentempo costs` prints only sums and stores nothing. What the collector stores are hourly sums, including the [usage per hour](#usage-per-hour), and shares per model family.
- **`tokentempo doctor` only reads,** and it writes nothing (at most it creates, like every command, the empty data folder).
  - From Claude Code: `hooks.PreToolUse`, `permissions.allow`, `statusLine` and `cleanupPeriodDays` in `settings.json`; in the `.claude.json` your sessions read (in the home or in Claude Code's folder) only whether `mcpServers.tokentempo` (user or project) exists, nothing else, the file contains foreign data; whether the [folder](cli.md#claude-codes-folder) that `setup` noted can be listed.
  - From the data folder: `install.json`; `ts` in `guard-log.jsonl`; `bootstrap_error` and `history_restored` in `collector.json`; `generated_at` in `session_history.json`; whether `history.sqlite3` is whole and has finished a collection, and the age of its copy; whether `budget.json`, `metering.json` and `config.json` are there and valid.
  - Besides: whether the skill link exists, and the version in the app's `Info.plist`.
  - It prints its verdicts, times and the paths of the installation and of Claude Code's folder. Of an error in `config.json` it names the line and column or the name of the setting that is dropped or looks misspelled, never what stands there. Of the settings in use it shows whether the guard is on and from which age the budget file counts as stale.
- **One setting of Claude Code while collecting.** The collector takes `cleanupPeriodDays` from Claude Code's `settings.json`, to know from when on all session logs were still there.
- **One setting of macOS.** With `language` on `auto`, the list of preferred languages (`AppleLanguages`) is taken from `~/Library/Preferences/.GlobalPreferences.plist`, or from `defaults` if that file cannot be used. Nothing else in it is used, and nothing of it is stored.
- **MCP tools pass on project paths.** `costs` and `reserve` give every connected agent the project paths and branch names of all projects in the window together with token sums (no message content). The window is 14 days unless the agent passes `days` (up to 3650). The server is registered only on request (`tokentempo setup --mcp`, or by hand); `setup` does not register it otherwise and says what it hands out when it does. If the server was registered with `--scope user`, this applies to every Claude Code session, also in projects that should not see each other.
- **The Mac app reads only what `tokentempo json` delivers** and has no network connection: the app's content security policy allows no network sources (the interface's `style=` attributes are allowed through `style-src-attr` so that its inline styles work). It starts only the fixed list of core calls (`json`, `json --no-costs`, `collect --force`, `collect --forget-names`, `config api_fallback`, `config language`, `config detected_periods`, `config collect_names`), without a shell. The app's own data: the marker of the first start, the display settings and the last state for the notification in the interface's storage, the login item (see below).
- **No credentials stored.** The Claude Code token is read only if the usage endpoint is explicitly switched on, and is never refreshed or stored.
- **No tokens used.** The main source triggers no model request.

## Thrifty

- The history of the percentages (SQLite) only on a change (≥ 0.5 points or a new window), kept for 400 days; the usage per hour beside it, also 400 days.
- Statusline file only on a change or every 5 minutes.
- The collector queries only when needed, with a growing pause; nothing while the Mac is unused.

## Files (`~/Library/Application Support/tokentempo/`)

| File | Contents |
|---|---|
| `state.json` | last state of the limits |
| `history.sqlite3` | history (time, window, percent, reset, source) and the [usage per hour](#usage-per-hour), project and branch names included, plus the kept [detected periods](forecast.md#detected-periods) (start, end, factor) and the lasting entries they were computed with, and the paths of the log folders the last successful collection read; readable by your user only (`0600`) |
| `history-copy.sqlite3` | a copy of `history.sqlite3`, renewed after each collection that read the session logs, at most about once an hour, so with the same contents, names included; `0600` |
| `history-damaged.sqlite3` | only after a damage: the last broken `history.sqlite3`, or a damaged copy found beside a history that was gone, set aside, names included; at most one; `0600` |
| `history.sqlite3-journal`, `history-copy.sqlite3-journal`, `history-damaged.sqlite3-journal` | the SQLite journals of these three: there while one is written, left behind by an interrupted write (and set aside with a damaged history); pages of the database, names included |
| `history.sqlite3.new`, `history-copy.sqlite3.new`, `history-damaged.sqlite3.new`, `history.sqlite3.empty` | only while a copy, a restore or a set-aside is under way: the new file before it takes the place of the old one (`.new`, names included), and an empty history to restore from when there is no usable copy (`.empty`, no data); `0600` |
| `percent_value.json` | how many million tokens a percent of the week limit brought, per week (with points, tokens and the share of Opus) and over 48 hours at a time, derived from the [usage per hour](#usage-per-hour) and your measurements; no names ([fields](cli.md#tokens-per-point)) |
| `usage.lock`, `changes.lock` | empty locks that keep two runs from reading or writing the usage per hour at once |
| `metering.json` | your [own entries](forecast.md#own-entries) (start, end, factor or `ignore`), only there after `metering add`; readable by your user only (`0600`) |
| `metering.lock` | empty lock that keeps two changes of your entries apart |
| `session_history.json` | weighted activity per hour of the last 12 weeks, from the [usage per hour](#usage-per-hour); hours from before all logs were still there may stay from the file as it was before. Also the [detected periods](forecast.md#detected-periods): start, end, factor and whether it is running |
| `collector.json` | state of the collector (beat, last run, errors, day, the converted periods, announced, finished detected and your own, and outcome of the benchmark run) |
| `benchmark.json` | error of the forecast rules per day and week, coverage, jump share, the periods it was computed with, announced, finished detected and your own (a detected one is derived from the usage per hour: start, end, factor): numbers only, no names or text from the logs, no personal data |
| `pending_drop.json` | unconfirmed big drop (possible early reset) |
| `config.json` | settings of the core |
| `budget.json` | budget state for agents |
| `budget.lock` | empty lock that keeps two writes of `budget.json` apart |
| `guard-log.jsonl` | subagent starts of the last 35 days: time (`ts`), session (`session_id`), identifier (`toolUseId`), type (`subagent_type`), model (`model`), family (`family`), level (`level`) and factor (`factor`) and the guard's decision (`decision`: `none`, `hint`, `ask`, `ask_unattended`); no task text |
| `guard-log.jsonl.lock`, `guard-log.jsonl.pruned` | empty files: the lock for counting and appending, and the mark of the last cleanup of the log (at most one a day) |
| `guard-log.jsonl.tmp` | only during that cleanup: the lines of `guard-log.jsonl` that stay, before they take its place |
| `costs-cache.json` | costs of the fields `costs` and `costs_previous` of `json` for the current and the previous week (the last 7 days without a week), the current week valid for 15 minutes: the same sums as `costs --json` (project path, branch, role, model family, tokens), and the paths of the log folders they were read from; no message text. After `collect --forget-names` only the time of the removal, until the next report |
| `baseline.json` | shares per model family (main session, subagents) over 14 days, once before the steering |
| `logs/collector.log` | output of the collector |
| `install.json` | the install record: origin (`clone` or `homebrew`) and its path, the Python, the time, the path of Claude Code's folder if `CLAUDE_CONFIG_DIR` was set, and what `setup` wrote (the exact statusline and hook commands, whether it registered the MCP server, the target of the skill link); no data from Claude Code |
| `app/`, `bin/tokentempo`, `setup.lock` | the copy of the core, the wrapper that starts it, the lock that keeps two runs of `setup` apart |
| `app.new-*`, `app.old-*` | only while `setup` or the collector replaces the copy of the core: the new and the previous copy, program files only; an interrupted run can leave them behind until the next replacement or `teardown` removes them |
| `.tmp-*` | a file being written, before it takes the place of the one it replaces, so with the same contents, names included for the cost reports; `0600`; a killed write leaves one behind, `collect --forget-names` removes those older than a minute |

## Usage per hour

Claude Code deletes its session logs after a while (30 days by default). So that a later evaluation still has the
past, `tokentempo collect` keeps in `history.sqlite3`, **for 400 days**, what the tokens of each hour were used for.
Older rows are dropped, and so is every name no row uses any more.

One row per hour (UTC) and combination of:

| Field | From the session log |
|---|---|
| folder | `cwd`; every folder in the system's temp area is stored as `(temp)`, because those paths carry session IDs |
| project | the repository around the folder (`.git`, for a worktree its main repository), else the folder itself |
| branch | `gitBranch` |
| model | full model ID |
| main session or subagent | `isSidechain` or the path `subagents/` |
| effort | `effort` |
| speed | `usage.speed` |
| agent role | `attributionAgent` |
| skill | `attributionSkill` |
| MCP server | `attributionMcpServer` |
| entry point | `entrypoint` |

With it the sums of input, output, cache-creation and cache-read tokens and of thinking tokens
(`output_tokens_details.thinking_tokens`), and the number of responses. A field the log does not have stays empty,
names are cut after 512 characters. The message and request IDs are read to count a response once and are not stored.

Beside it: the subscription plan with the time it changed (known only with the usage endpoint switched on; the
Keychain is not read for this), the time of the last successful run and the first hour from which on all logs were
still there.

**Never stored:** messages, prompts, tool input, session IDs.

To find the project, tokentempo looks for `.git` in folders inside your home and temp folders, and reads at most
4 KB of a `.git` file (a worktree names its repository there). Folders elsewhere, such as network drives, are not
looked at.

### Switching the names off and removing them

`tokentempo config collect_names off` keeps folder, project, branch, agent role, skill and MCP server out of every
hour written from then on. Model, effort, speed, entry point and all numbers are still collected. The default is on.
If `config.json` is there but cannot be read, is not a JSON object, or has something other than `true` or `false` as
`collect_names`, no names are stored. `tokentempo config` then refuses to write into a file it cannot use, so the
choice is not overwritten, and `tokentempo doctor` reports it by key name only, never with a value.

`tokentempo collect --forget-names` removes the names already stored and keeps the numbers. It needs the setting to be
off first. It also removes the reports in `costs-cache.json`. The costs still show names, because they are read from the session logs
of Claude Code, and the next report writes them to `costs-cache.json` again. Names also remain in those logs, in
`guard-log.jsonl` (agent roles) and in backups such as Time Machine.

The settings of the Mac app have a button that runs the same command, while `collect_names` is off and names are
stored, and asks first: whoever switches the storing off there can also remove there what is already stored. Names
count as stored as long as a file of the history [may still hold them](cli.md#json-all-data-for-the-interface), for
example after a removal that did not finish.

A history that is damaged, gone or empty is [restored from the copy](cli.md#restoring-the-history). So whoever deletes
`history.sqlite3` by hand also has to delete `history-copy.sqlite3`, else the history comes back.

`tokentempo collect --forget-names` also writes the copy anew from the history without names and deletes
`history-damaged.sqlite3`, whatever an interrupted copy or restore left behind, and temporary files older than a minute.
After a restart without a usable copy it keeps `history-damaged.sqlite3`, the only source of the earlier percentages,
and says so.

`tokentempo teardown --purge` deletes all of it with the data folder.

`tokentempo json` reads the project names and their sums from it for `costs.projects` and `costs_previous.projects`
([points per project](cli.md#field-costs-in-json)), with control and bidi characters in a name replaced; `costs --json`
and the MCP server do not carry them.

## Files of the Mac app

| Place | Contents |
|---|---|
| `~/Library/Application Support/io.github.muellerei.tokentempo/first-run-done` | empty marker: the first start has happened |
| `~/Library/Application Support/io.github.muellerei.tokentempo/window.json` | size of the window in points and its position, nothing else |
| `~/Library/WebKit/io.github.muellerei.tokentempo`, `~/Library/Caches/io.github.muellerei.tokentempo` | the interface's storage (display settings, last state for the notification), WebKit caches |
| Login item with the system (`SMAppService`, visible in "Login Items") | only if "Launch at login" is on |

Deleting: `tokentempo teardown` (`./uninstall.sh` in the clone) asks the app to unregister its login item and warns if that fails. `tokentempo teardown --purge` (`./uninstall.sh --purge`) also removes the app, its own data and the core data folder. See the [CLI guide](cli.md#setup-and-teardown-install-and-remove) for how teardown identifies its entries, including legacy statuslines.

## Known limits

- `costs` and `reserve` with a large `days` (up to 3650) read all transcripts: measured 26.6 s for 3650 days against
  6.6 s for 14 days. The MCP server does not answer other requests in that time.
- A rejected or failed agent start counts as running for up to 60 s, because the guard writes the log before the
  start and there is then no `meta.json` for it.
- The cache files listed in `shared_caches` are read without checking owner or permissions. If one of them lies in a
  folder every account can write to, such as `/tmp`, another account on the same Mac can create it while it is
  missing and feed wrong values into the display, the history and `budget.json`. List only files in your own folders.
- The names of the usage per hour lie readable in `history.sqlite3` and its copy for every program that runs as you, like the
  session logs themselves, only for longer.
- macOS may refuse a background process the content of a file under `~/Documents`. A worktree there then counts as a
  project of its own.
