# Privacy and data thrift

## Principles

- **Everything stays local.** tokentempo sends no data anywhere, has no analytics and no account.
- **No content.** From the Claude Code histories only timestamps, token counts, model ID, git branch (`gitBranch`), the marker for subagents (`isSidechain`) and the working directory (`cwd`) are read, never message text. Next to subagent transcripts only `agentType` and `toolUseId` are read from `meta.json`, never the task text (`description`). From `guard-log.jsonl` `costs` reads only `toolUseId`, type, requested family, level and factor. `tokentempo costs` prints only sums and stores nothing. `tokentempo doctor` only reads: from `settings.json` the entries for `hooks.PreToolUse`, `permissions.allow` and `statusLine`, from `~/.claude.json` only whether `mcpServers.tokentempo` (user or project) exists (nothing else, the file contains foreign data), from `guard-log.jsonl` only `ts`, plus the existence of the skill link, `install.json` and the version in the app's `Info.plist`; it prints none of these contents and writes nothing (at most it creates, like every command, the empty data folder). What is stored are hourly sums and shares per model family.
- **MCP tools pass on project paths.** `costs` and `reserve` give every connected agent the project paths and branch names of all projects in the window together with token sums (no message content). The window is 14 days unless the agent passes `days` (up to 3650). The server is registered only on request (`tokentempo setup --mcp`, or by hand); `setup` does not register it otherwise and says what it hands out when it does. If the server was registered with `--scope user`, this applies to every Claude Code session, also in projects that should not see each other.
- **The Mac app reads only what `tokentempo json` delivers** and has no network connection: the app's content security policy allows no network sources (the interface's `style=` attributes are allowed through `style-src-attr` so that its inline styles work). It starts only the fixed list of core calls (`json`, `collect --force`, `config api_fallback`, `config language`), without a shell. The app's own data: the marker of the first start, the display settings and the last state for the notification in the interface's storage, the login item (see below).
- **No credentials stored.** The Claude Code token is read only if the usage endpoint is explicitly switched on, and is never refreshed or stored.
- **No tokens used.** The main source triggers no model request.

## Thrifty

- History (SQLite) only on a change (≥ 0.5 points or a new window), kept for 400 days.
- Statusline file only on a change or every 5 minutes.
- The collector queries only when needed, with a growing pause; nothing while the Mac is unused.

## Files (`~/Library/Application Support/tokentempo/`)

| File | Contents |
|---|---|
| `state.json` | last state of the limits |
| `history.sqlite3` | history (time, window, percent, reset, source) |
| `session_history.json` | hourly activity sums from the Claude Code histories |
| `collector.json` | state of the collector (beat, last run, errors, day, announced periods and outcome of the benchmark run) |
| `benchmark.json` | error of the forecast rules per day and week, coverage, jump share, the announced periods of the shipped list it was computed with: numbers only, no fields from the logs, no personal data |
| `pending_drop.json` | unconfirmed big drop (possible early reset) |
| `config.json` | settings of the core |
| `budget.json` | budget state for agents |
| `guard-log.jsonl` | subagent starts of the last 35 days: time (`ts`), session (`session_id`), identifier (`toolUseId`), type (`subagent_type`), model (`model`), family (`family`), level (`level`) and factor (`factor`) and the guard's decision (`decision`: `none`, `hint`, `ask`, `ask_unattended`); no task text |
| `costs-cache.json` | costs of the fields `costs` and `costs_previous` of `json` for the current and the previous week (the last 7 days without a week), the current week valid for 15 minutes: the same sums as `costs --json` (project path, branch, role, model family, tokens), no message text |
| `baseline.json` | shares per model family (main session, subagents) over 14 days, once before the steering |
| `logs/collector.log` | output of the collector |
| `install.json` | the install record: origin (`clone` or `homebrew`) and its path, the Python, the time, and what `setup` wrote (the exact statusline and hook commands, whether it registered the MCP server, the target of the skill link); no data from Claude Code |
| `app/`, `bin/tokentempo`, `setup.lock` | the copy of the core, the wrapper that starts it, the lock that keeps two runs of `setup` apart |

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
- A line in the session logs with `Infinity` as a token count or timestamp aborts the cost report, also the
  "Costs" section of the app. Claude Code does not write such values; the cold start reads the same
  logs and would have the same limit.
- The cache files listed in `shared_caches` are read without checking owner or permissions. If one of them lies in a
  folder every account can write to, such as `/tmp`, another account on the same Mac can create it while it is
  missing and feed wrong values into the display, the history and `budget.json`. List only files in your own folders.
