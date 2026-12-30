# Architecture

How tokentempo is built today: which parts there are, how the numbers flow, where things live and which
tools it is built with.

## Overview

tokentempo consists of a **core** in Python and several **displays** that only read what the core delivers.
The core gets its numbers in three ways, stores them locally and computes the forecast from them.

```
 INPUTS                            CORE (Python, src/tokentempo)                OUTPUTS / DISPLAYS
 ──────                            ─────────────────────────────                ──────────────────

 Claude Code                       ┌───────────────────────────────┐
 (after every answer) ──JSON──────▶│ statusline   (main input)     │──────────▶ Statusline in Claude Code
                                   │                               │            (own short display or
 launchd (every 15 min) ──────────▶│ collect      (fallback)       │             chained foreign script)
   ├ caches of other scripts       │   1. caches                   │
   └ usage endpoint (opt-in)       │   2. endpoint (opt-in)        │
                                   │                               │
 ~/.claude/projects/**/*.jsonl ───▶│ collect      (usage per hour, │
 (counters and metadata only)      │   once an hour; bootstrap)    │
                                   └───────────────┬───────────────┘
                                                   ▼
                                   ┌───────────────────────────────┐
                                   │ Data folder (Application      │
                                   │ Support/tokentempo):          │
                                   │ state.json, history.sqlite3,  │
                                   │ session_history.json,         │
                                   │ budget.json, benchmark.json, │
                                   │ guard-log.jsonl, ...          │
                                   └───────────────┬───────────────┘
                                                   ▼
                                   ┌───────────────────────────────┐
                                   │ forecast.py / forecasts.py:   │
                                   │ forecast, factor, level ↗→↘■, │
                                   │ band (benchmark.py, daily)    │
                                   │ budget.py, costs.py           │
                                   └──┬──────┬──────┬──────┬───────┘
                                      │      │      │      │
              tokentempo json ────────┘      │      │      └──── budget --json ─▶ agents
                    │                        │      │            (budget.json)
                    ▼                        │      │
 ┌──────────────────────────────────┐        │      └── guard (PreToolUse) ─────▶ guard at a
 │ MAC APP (app/)                   │        │                                    subagent start
 │                                  │        │
 │  Shell: Rust/Tauri (src-tauri)   │        └── mcp (stdio) ────────────────────▶ agents via MCP
 │   • calls the core only from a   │            budget_status, reserve, costs,     (docs/mcp.md)
 │     fixed list: json, json       │            baseline_compare, rhythm,
 │     --no-costs, collect --force, │            guard_stats
 │     collect --forget-names and   │
 │     config for api_fallback,     │
 │     language, detected_periods,  │
 │     collect_names                │
 │   • menu bar, Dock, window,      │
 │     ticker every 3 min           │
 │             ▲ desktop.js         │
 │  Interface: app/ui/index.html    │
 │   (vanilla JS, computes nothing  │
 │    itself)                       │
 └──────────────────────────────────┘
```

## The parts

### Statusline hook (main input)

After every answer Claude Code calls the statusline command and hands over a JSON with the current limits.
`tokentempo setup` enters `tokentempo statusline` as that command (`src/tokentempo/installer.py`). If there was already
a statusline script of its own, it is not replaced but chained (`chain_statusline_command`):
tokentempo reads the numbers along and then returns the output of the old script. Without chaining,
tokentempo shows a short display of its own such as `↗ 42 % ▸ 78 %`.

The hook must never crash, or it disturbs Claude Code. It writes `state.json` only on changed values or
after 5 minutes and puts every change into the history. Then it keeps `budget.json` up to date (under a file lock,
only on a change or every 5 minutes) and, if the budget is tight or unknown, appends a warning segment to the
output (`statusline_warning`).

### Collector (fallback)

launchd starts `tokentempo collect` every 15 minutes. The collector does something only if the statusline has
delivered nothing for a while (default 30 minutes) and the Mac is not asleep. Then it tries in order: cache files of
other statusline scripts, the unofficial usage endpoint (only if switched on). It lengthens its own
pauses when nothing changes.

### Cold start from the session logs

At the first start there is no history yet, so the [cold start](../GLOSSARY.md#cold-start) builds a rough weekly rhythm
from the local Claude Code logs: the hourly values of the last 12 weeks in `session_history.json`, written from the
usage per hour (below). The first run of the collector reads the logs that still exist, which can take minutes, so
`setup` reads none; `tokentempo bootstrap` does the same on demand. Only timestamps, token counts and metadata are
read, never message content.

### Usage per hour

Before anything else, `collect` brings back a history that is damaged, gone or empty. The gathering below and
`collect --forget-names` do so again under `usage.lock` and write nothing while that is still due (`historycopy.py`,
[when and how](cli.md#restoring-the-history)); the statusline and the poll in `collect` record their values without
this check. The copy it restores from is made with SQLite's backup after each run that read the logs, checked, and
only then put in the place of the old copy. The decision:
[ADR 0032](adr/0032-the-history-heals-from-an-hourly-copy.md).

After its other work, however that ended, `collect` adds to `history.sqlite3` what the tokens of each hour were used
for (`usagehours.py`, fields: [privacy.md](privacy.md#usage-per-hour)). The logs come from
[Claude Code's folder](cli.md#claude-codes-folder) as `setup` noted it and from the default folders. The table
`harvest_roots` holds the folders of the last success, replaced in the same transaction: a folder that is not in it
has all logs read again. While the noted folder cannot be listed, nothing is read or written. The percentages and `budget.json` are stored
before, because reading the logs can take minutes. It reads from one hour before the hour of the last success, since a
response written on several lines can cross into the next hour, and replaces an hour only as a whole and only if it
has not shrunk, so deleted logs take nothing away. A run does nothing if the last success was in the same hour, and
`collect --force` (the app, with a time limit) leaves a backlog of more than 24 hours to the LaunchAgent. All logs are
read first, then one transaction writes, so the statusline does not wait. An error is noted as `bootstrap_error` in
`collector.json` until the next success.

After the rows are stored, `refresh_changes` writes `session_history.json` from them alone, under `changes.lock`: the
weighted sum of every hour of the last 12 weeks, with the [detected periods](forecast.md#detected-periods). For these
it reads the samples, the rows and your [own entries](forecast.md#own-entries), hands them to `changes.py` and keeps the finished findings in the table `findings`,
in one transaction before the file is written. If the search fails, the series is written all the same, with the
periods of the file as it was, and the error is noted. Before the first hour from which on all logs were still there, an
hour keeps the higher value of the file as it was and the table, and an empty table writes nothing, so an installation
that was updated keeps its old values until the first run is done.
If this write fails, the stored usage stays and the next run writes the file, also within the same hour.

### Forecast

`forecast.py` computes from history and rhythm where usage lands at the reset, the [factor](../GLOSSARY.md#factor) and from that the [level](../GLOSSARY.md#level): room (`↗`), on pace (`→`), ease off (`↘`), limit (`■`), [early](../GLOSSARY.md#early) ("too early") while neither the blend nor the share value gives a number (the share value is the point only without comparable weeks and only from 10 % of the time; likewise the 5-hour window waits for 10 % of the time). `forecasts.py` gathers the inputs for this (history, rhythm, result of the benchmark) and is the
common place for all outputs. It also puts together the periods that count (`effective_periods`): the announced list,
the finished detected periods in which a percent brought more and your own entries from `metering.json`. `benchmark.py` recomputes once a day in the collector, and after a change of the
converted periods, how accurately each rule would have hit, and delivers the width of the band (`benchmark.json`); it imports from `forecast.py`, not the other way round. Details: [forecast.md](forecast.md).

### Displays

- **Mac app** (`app/`): a Tauri shell around the interface `app/ui/index.html`. Through the adapter
  `app/ui/desktop.js` (object `desktop`) the interface calls only named capabilities of the shell. The shell calls the core from a fixed
  list (`json`, `json --no-costs`, `collect --force`, `collect --forget-names`, `config api_fallback on|off`, `config language auto|de|en`, `config detected_periods on|off`,
  `config collect_names on|off`), without a shell, with a timeout and abort of the
  whole process group. Every 3 minutes it triggers an event, on which the interface calls
  `tokentempo json --no-costs` (also with the window hidden; a JS timer would be throttled there) and draws the
  window, menu bar and Dock badge. The cost report is read on its own path: with the costs on and the window
  visible, `tokentempo json` follows, nothing waits for it, only one runs at a time, and the interface takes only
  `costs` and `costs_previous` from it. It rereads the histories only every 15 minutes, otherwise the report comes
  from the cache. That read has a time limit of 100 s, because without a valid cache it can take a minute on a
  loaded machine. Structure and building: `app/README.md`.
- **Statusline**: see above.

### Measured decisions of the app and the statusline

**Beat from the shell.** The refresh (3 minutes) comes from the shell, not from a JS timer. Measured with the window
hidden (2 Dec 2026): 32 of 32 events of the shell arrived on the beat, the JS timer only 27, four of them only after
117 s (WebKit throttles).

**Click on the menu bar item.** The shell places the window from the position of the click. After hiding there is
a lock of 500 ms against showing it again immediately: The loss of focus hides the window before the click on the
item, otherwise the second click would open it again at once.

**Cache of the costs.** The costs of the app (the current subscription week and the week before, 50 items per list) live
in `costs-cache.json`, one entry per week keyed by its start: the current week for 15 minutes, the previous week as long
as its start is the same, because it is complete. Each entry names the resolved log folders that could be listed and
counts for those only, so sums that lack a folder do not outlive its return; nothing is saved if these folders change
during the read. A cold cache reads the logs once for both weeks and splits the entries by time; two separate reports
would read the files of the current week twice. Measured cold 3.6 to 6.9 s for both weeks with 50 rows per list (five
runs, median 4.3 s), with the cache under 0.1 s. A cache was chosen instead of a shorter window because the window shows
the costs only while it is open and the number should apply to the whole week; a delay of up to 15 minutes is uncritical
there. Without a cache every call of `json` with the costs would reread all histories.

**Statusline: extra work per call** (Python 3.11.8, 1 Dec 2026, copy of the real data folder, limit 50 ms):

| Measurement | Median |
|---|---|
| update `budget.json` plus segment, file fresh (throttle applies) | 0.04 ms |
| the same, file stale (is rewritten) | 1.2 ms |
| determine the language (`language: auto` starts `defaults`), only if the segment appears and the statusline is chained | 4.4 ms |
| whole call with and without segment (25 runs per variant, chained statusline) | 180 ms and 174 ms, difference within the noise |

The worst case is about 6 ms. The runtime of the whole call goes almost entirely to the chained statusline command.
`statusline_warning: false` only hides the segment, the statusline keeps writing `budget.json`.

**Statusline: week forecast after the change to the blend** (6 Dec 2026, median each over 50 calls). Without a chained
statusline command the statusline computes the forecast itself (`menu_title` → `build_forecasts`); the look back
(`accuracy`) rebuilds the heights of each measured week and grows with the number of weeks.

| Measurement | Python 3.11.8 | Python 3.9.6 |
|---|---|---|
| `forecast_week`, copy of the real data folder (one finished measured week, 69 samples) | 1.06 ms (before 0.82 ms) | |
| `forecast_week`, worst case synthetic (10 finished measured weeks, 18 weeks of log, `benchmark.json` present) | 1.98 ms | 3.45 ms |
| `build_forecasts` including reading `benchmark.json` and the samples, worst case | 3.33 ms | 5.32 ms |

**Statusline: weeks at the limit and announced periods** (29 Dec 2026, medians, other programs were running). Same
synthetic worst case, the first three rows with the core before and after the change in turn, 150 calls each; the
last row over 100 calls with a period in the list.

| Measurement | Python 3.11.8 | Python 3.9.6 |
|---|---|---|
| `forecast_week` without a period or a week at the limit | 2.60 ms (before 2.61 ms) | 4.26 ms (before 4.16 ms) |
| `forecast_week`, one announced period | 3.75 ms | 5.66 ms |
| `forecast_week`, all ten earlier weeks at the limit | 3.61 ms (before 2.61 ms) | 5.41 ms (before 4.07 ms) |
| `build_forecasts` including reading `benchmark.json` and the samples, one announced period | 5.49 ms | 9.16 ms |

More than 10 weeks do not occur: The forecast reads samples of the last 70 days. The benchmark itself never runs in
the statusline, only once a day in `collect`.

## Files

### In the repository

| Place | Contents |
|---|---|
| `src/tokentempo/` | core (modules see below) |
| `src/cli.py` | command line, entry point for all calls |
| `scripts/check.sh` | all tests: core under `python3` and `/usr/bin/python3` (3.9), interface (`node --test`), shell (`cargo test`), all at the same time; single parts with `python`, `ui`, `rust` |
| `scripts/hooks/pre-commit` | before every commit with staged files runs the core tests (they also read the docs, workflows, scripts and `app/`), plus `ui` for `app/ui`, `app/ui-tests` and `src/tokentempo`, plus `rust` for `app/src-tauri` and `docs/cli.md`; active with `git config core.hooksPath scripts/hooks` |
| `install.sh`, `uninstall.sh` | thin shells for the clone: find a Python and run `tokentempo setup` and `tokentempo teardown` |
| `scripts/check-app-bundle.sh` | judges a built app: fixed identifier, valid signature, both architectures, version, the file of licence notices; used by the release and testable alone |
| `scripts/check-licence-notices.py` | checks the file of licence notices against `cargo tree` of both targets: every crate, a text of its own for every needed part of its licence, no placeholder, a source line for MPL-2.0 ([ADR 0026](adr/0026-licence-notices-come-from-cargo-about.md)) |
| `scripts/ci-retry.sh` | `<run-id> [<owner/repo>]`: waits for a run of GitHub Actions and starts its failed jobs again, at most five times, only when GitHub had no runner for every one of them (read from the annotation of the job, because such a job ends as `cancelled` like one cancelled by hand); needs `gh` |
| `.github/workflows/` | `ci.yml` (checks on every push and pull request), `release.yml` (the release, see [Release](#release)) |
| `tests/` | tests with `unittest` |
| `app/` | Mac app: `ui/` (interface `index.html`, adapter `desktop.js`, texts `texts.js`, sentence text `weektext.js`; the folder the app bundles), `ui-tests/` (tests of the interface), `src-tauri/` (shell in Rust), `build.sh` |
| `docs/` | this documentation |

### After the installation

`tokentempo setup` (from the clone: `./install.sh`) copies the core to `~/Library/Application Support/tokentempo/app/`
(`src/cli.py`, `src/tokentempo/`, `skills/`) and writes `bin/tokentempo` there, a small shell script that starts
`app/src/cli.py` with the Python it found. It also writes `install.json` (the [origin](../GLOSSARY.md#origin), the
Python and what `setup` itself wrote, so that `teardown` takes back no more than that). The wrapper starts the copy
only; it never reads the clone, which usually lies in Documents, closed to background processes. Changes in the repo
take effect only after `tokentempo setup` (or `./install.sh`) again, which compares the files by hash and writes
only what changed. If the origin is Homebrew's `opt/tokentempo/libexec`, the wrapper starts the core from there
while the folder exists and falls back to the copy otherwise; `collect` keeps the copy current. Fields and
switches: [cli.md](cli.md#setup-and-teardown-install-and-remove). The decision: [ADR 0023](adr/0023-setup-is-a-command-of-the-core.md).

| File in the data folder | Contents |
|---|---|
| `state.json` | last known state of the limits |
| `history.sqlite3` | history (changes only) and the [usage per hour](privacy.md#usage-per-hour), `0600` |
| `history-copy.sqlite3` | copy of `history.sqlite3` to restore it from, `0600` |
| `history-damaged.sqlite3` | the last broken history, or a damaged copy beside a lost one, set aside, `0600` |
| `history.sqlite3-journal`, `history-copy.sqlite3-journal`, `history-damaged.sqlite3-journal` | SQLite journals of the three |
| `history.sqlite3.new`, `history-copy.sqlite3.new`, `history-damaged.sqlite3.new`, `history.sqlite3.empty` | short-lived files of a copy, a restore or a set-aside (`historycopy.py`) |
| `usage.lock`, `changes.lock` | locks of the usage per hour: reading the logs, writing the database |
| `session_history.json` | weighted activity per hour of the last 12 weeks, written from the usage per hour |
| `percent_value.json` | what one percent of the week limit brought, written from the usage per hour ([fields](cli.md#tokens-per-point)) |
| `metering.json`, `metering.lock` | your own periods (`metering add`) and the lock for changing them |
| `install.json` | the install record: origin, Python, Claude Code's folder, what `setup` wrote ([cli.md](cli.md#installjson)) |
| `setup.lock` | lock that keeps two runs of `setup` or `teardown` apart |
| `app/`, `bin/tokentempo` | the copy of the core and the wrapper |
| `app.new-*`, `app.old-*` | the new and the previous copy while the copy is replaced (`installer.replace_tree`) |
| `collector.json` | beat and pauses of the collector, plus `bench_day`, `bench_periods`, `bench_error`, `bench_slow` of the benchmark run and `history_restored` (when the history was last restored, and whether from the copy) |
| `benchmark.json` | result of the daily benchmark, [cli.md](cli.md) |
| `config.json` | settings (optional), see [settings.md](settings.md) |
| `pending_drop.json` | unconfirmed big drops (possible early reset) |
| `costs-cache.json` | compact cost reports (50 per list) for the fields `costs` and `costs_previous` of `json`, one entry per week keyed by its start: the current week valid for 15 minutes, the previous week as long as its start is the same, each only for the log folders it names (`paths.costs_cache_file()`, written by `app.costs_detail`) |
| `logs/` | logs of the collector |
| `budget.json`, `budget.lock` | budget state for agents (schema in [cli.md](cli.md)) and its write lock |
| `guard-log.jsonl` | starts that the guard has seen (written by `guard.py`, read by `costs` and `guardstats`), 35 days |
| `guard-log.jsonl.lock`, `guard-log.jsonl.pruned` | lock for appending and counting; marker of the last cleanup (at most once a day) |
| `.tmp-*`, `guard-log.jsonl.tmp` | short-lived temp files when writing a file atomically and when cleaning up the log. Both disappear on the rename |
| `baseline.json` | starting state of the model shares (`paths.baseline_file()`, written by `costs --baseline`) |

Outside the data folder the Mac app creates only:

| Place | Contents |
|---|---|
| `~/Applications/TokenTempo.app` | the built app (`app/build.sh`, or copied by `tokentempo setup` from an origin that holds a bundle) |
| Login item (no path: registered with the system through `SMAppService`) | setting "Launch at login"; state and switching come from the system |
| `~/Library/Application Support/io.github.muellerei.tokentempo/first-run-done` | marker of the first start: Without it the app switches the login on once |
| `~/Library/Application Support/io.github.muellerei.tokentempo/window.json` | the remembered window in logical points: `width`, `height`, and `x`, `y` once you have moved the window (the setting hide on blur does not matter); a missing or damaged file, or one without `x`, `y`, means 480 × 820 under the symbol |
| `~/Library/WebKit/io.github.muellerei.tokentempo`, `~/Library/Caches/io.github.muellerei.tokentempo` | the interface's storage (display settings, last state for the notification) and caches |

`tokentempo teardown` (`uninstall.sh`) always removes the login item, with `--purge` also the other places of the table.

## Modules (`src/tokentempo`)

| Module | Job |
|---|---|
| `paths.py` | data folder (`TOKENTEMPO_HOME` for tests) and file paths |
| `jsonio.py` | read JSON and JSONL, write JSON atomically |
| `locking.py` | exclusive file lock with a short wait (`budget.json`, `guard-log.jsonl`, usage per hour) |
| `config.py` | settings with safe defaults and range checks |
| `model.py` | `Window`, `Snapshot` |
| `sources.py` | statusline JSON, credentials, usage endpoint |
| `store.py` | SQLite history, writes only changes; keeps the database private |
| `historycopy.py` | the copy of the history after a collection and the way back to it; removes every copy that may hold forgotten names |
| `sessionlogs.py` | reader of the session logs (time, token counts and metadata; never content) |
| `usagehours.py` | usage per hour from the same reader: projects, replacing of hours, retention, the hourly values of the cold start |
| `costs.py` | token costs from the same reader; baseline of the model shares; costs per project, branch and role (`costs`) |
| `guard.py` | guard for subagents (PreToolUse hook): effective model, running subagents, decision |
| `mcp.py` | read-only MCP server on stdio (JSON-RPC with the standard library) over the same functions as the commands |
| `forecast.py` | profile, forecast (blend), band, `k` and heights of earlier weeks (continued past the limit), accuracy, reconstruction, estimates, rhythm |
| `benchmark.py` | daily benchmark: error per rule, error by distance, coverage, hint, `jump_share` |
| `forecasts.py` | forecast for the current state, common to all outputs |
| `changes.py` | search for periods in which a percent brought more or fewer tokens, the rule for holding on to them, reading them from `session_history.json`; pure functions |
| `metering.py` | the list of announced periods, how detected ones and your own join it, and the conversion of past weeks to the running week's tariff; pure functions |
| `ownentries.py` | `metering.json`: the one place that reads, checks and writes your own periods |
| `budget.py` | budget state for agents (`budget.json`): level with hysteresis, tightest window, decision flags; reserve (factor after a use) and `typical_week` (tokens and limit percent of a typical week) |
| `installer.py` | `setup` and `teardown`: the flow, one function per step, places and runners passed in (so tests need no real `launchctl`), the trust check, the copy, the install record, the wrapper, the collector, the app |
| `claude_config.py` | the entries of `setup` in files of Claude Code (statusline, hook, MCP server, skill link) and their counterparts in `teardown`; removes only what the install record's `wrote` names; its own module so that no other step can touch these files |
| `steps.py` | what a step hands back (`Line`, `Result`) and the command runner; a leaf module shared by `installer.py` and `claude_config.py` |
| `ownership.py` | what `setup` owns and how to recognize it: the places (`Layout`), hashes of the copy, the install record, quoting of paths in commands and the levels at which an entry of a foreign file counts as ours; a leaf module shared by `installer.py`, `claude_config.py` and `doctor.py` |
| `i18n.py` | texts German/English, symbols, number formats (decimal comma, thousands dot) |
| `guardstats.py` | look back at the guard from `guard-log.jsonl` (starts per decision, family, level); its own module so that the hook `guard.py` stays small |
| `doctor.py` | check the setup (`doctor`): one check function per item, read only; from Claude Code's `.claude.json` only the entry `tokentempo` is read |
| `app.py` | statusline hook, collector, bootstrap, JSON export, setting changes; `reserve` (factor after a use, common to `budget --reserve...` and MCP) |

Commands in `cli.py`: `statusline`, `collect`, `bootstrap`, `json`, `config`, `metering`, `budget`, `costs`, `guard-stats`, `doctor`, `setup`, `teardown`, `mcp`, `guard`.
Description and schema: [cli.md](cli.md).

## Adding an announced period

The list is `ANNOUNCED` in `metering.py`. It holds only periods that apply to every model and plan without a break;
anything narrower would convert weeks of people it never applied to.

1. Read Anthropic's announcement: start, end (with time zone) and factor.
2. Add the entry with full hours in epoch seconds, a comment with the source, and keep the list ascending and without
   overlap.
3. Run `tests/test_metering.py`, it checks the form of the list.
4. Add a line to `CHANGELOG.md`.
5. Release. Installed copies learn of a period only from an update.

## Technology stack

| Area | Technology | Remark |
|---|---|---|
| Core | Python ≥ 3.9, standard library only | no packages to install; `setup` looks for a Homebrew or system Python |
| Storage | SQLite (`sqlite3` from the standard library), JSON files | everything local in the data folder, JSON written atomically |
| Scheduling | launchd (macOS) | LaunchAgent, every 15 minutes |
| Connection to Claude Code | statusline command in `~/.claude/settings.json`, session logs | |
| Mac app | HTML, CSS, JavaScript (no bundler, no framework) in a Tauri shell, Rust | Tauri 2.13.0 with the plugins `global-shortcut`, `single-instance`, plus `objc2-service-management` for the login item and `objc2-user-notifications` for notifications ([ADR 0027](adr/0027-notifications-go-straight-to-usernotifications.md)); macOS only, built locally (`app/build.sh`) or universal by the release workflow, signed ad hoc only with the fixed identifier `io.github.muellerei.tokentempo`, not notarized; no network sources (CSP) |
| Installation | `tokentempo setup` and `tokentempo teardown` in the core; thin Bash shells (`install.sh`, `uninstall.sh`) for the clone | macOS only |
| Tests | `unittest` | without network, without real Claude data |

The Mac app needs neither the Claude desktop app nor Python in the shell: It talks to the core only through the
command line (contract: [cli.md](cli.md)). A later core in another language would need no change to the shell
as long as it fulfills this contract.

## Release

A pushed tag `v<version>` runs `.github/workflows/release.yml` on pinned images, in two stages: the job `build` on `macos-15`, the jobs after it on `ubuntu-24.04`, because macOS runners are scarce and they need no Mac tool. The job `build` (steps 1 and 3 to 6) runs code that is not ours (`cargo install`, the build scripts of every crate), so it holds a read token only and no OIDC token. The job `publish` (steps 2, 7 and 8) holds the rights to publish and to sign, runs only our own steps on the zip it gets from `build` as an artifact, and starts only after `build` has passed. In this order, and a failing step stops the release before anything is published:

1. The tag must equal `__version__` in `src/tokentempo/__init__.py`, and the changelog needs a non-empty section for the version (`scripts/release-notes.sh`), which becomes the release notes.
2. The job `publish` downloads the zip of step 6 with `actions/download-artifact`, which compares the digest with the one measured at upload and stops on a difference (`digest-mismatch: error`, set in the workflow and held by a test). That protects the transfer between the jobs only, not against a build that was manipulated in `build`. It then makes the source archive `tokentempo-<version>.tar.gz` with `git archive`; the SHA-256 of both files goes into the notes.
3. The licence notices of the Rust crates in the app are made and checked ([ADR 0026](adr/0026-licence-notices-come-from-cargo-about.md)). `cargo about` (0.9.3, installed with `--locked --features cli`) writes `app/src-tauri/target/licence-notices/LICENSES.txt` from `Cargo.lock`, `app/src-tauri/about.toml` and `app/src-tauri/about.hbs`, with the own `LICENSE` in front. `scripts/check-licence-notices.py` stops the release when a crate from `cargo tree` (both targets) is missing, a needed part of a licence has no text from the crate's own source, a placeholder (`<year>`, `<copyright holders>`, `<owner>`) is left, or an MPL-2.0 crate has no source line. The same commands run locally from `app/src-tauri`; the workflow step is the reference.
4. The app is built universal (`cargo tauri build --bundles app --target universal-apple-darwin --config <json>`, Tauri command line 2.13.0 installed with `--locked`). The JSON puts the file of step 3 into the bundle (`bundle.resources`, map form, target `LICENSES.txt`), before the signature is made. The signature, ad hoc with the fixed identifier, comes from `tauri.conf.json`. `app/build.sh` builds without the file.
5. `scripts/check-app-bundle.sh` checks the built bundle: identifier `io.github.muellerei.tokentempo`, a valid signature (`codesign --verify --deep --strict`), both architectures (`lipo -archs`), the version, and the file `Contents/Resources/LICENSES.txt` (present, not empty; no switch).
6. `ditto -c -k --keepParent` packs `TokenTempo-<version>-universal.zip`. The zip is unpacked twice (with `unzip` and with `ditto`) and the check runs again on both results, so the zip is judged and not only the build. Its SHA-256 goes into the summary of the run, and the zip is uploaded as an artifact for `publish` (from `0.3.0`; [ADR 0026](adr/0026-licence-notices-come-from-cargo-about.md) ended [ADR 0025](adr/0025-the-first-releases-ship-the-source-only.md)).
7. A provenance attestation (`actions/attest-build-provenance`) is attached to both files, the source archive and the zip. It comes before the release, so a failure leaves no half release.
8. `gh release create` publishes the source archive and the zip as the two assets. A version with a hyphen (`0.1.0-beta.1`) becomes a pre-release.

Whoever distrusts a file checks where it comes from (the same for the zip, `TokenTempo-<version>-universal.zip`; the Homebrew formula checks the SHA-256 only):

```bash
gh attestation verify tokentempo-<version>.tar.gz --repo muellerei/tokentempo --source-ref refs/tags/v<version>
```

The check passes only for a file made by this repository's workflow from that tag; `--source-ref` is what pins the tag. The licence notices of the crates are inside the app, in `Contents/Resources/LICENSES.txt` (step 3).

**Rehearsal before a tag:** the workflow can be started by hand (Actions, "release", Run workflow, or `gh workflow run release.yml --ref <branch>`). A manual run takes the version from `__version__`, runs the job `build` (steps 1 and 3 to 6), uploads the zip as an artifact, and a second job `rehearsal` (a read token, no OIDC token, no `cargo`) downloads it again with `digest-mismatch: error`. The rehearsal attests and publishes nothing: an attestation would stay in the public Sigstore log for a build that is no release. The artifact of a run can be downloaded by anyone who can read the repository, which is why the licence notices are in the app.

## Tests

```bash
cd tests && python3 -m unittest            # core
cd app/src-tauri && cargo test             # shell: list of core calls, timeout, process group, permissions
cd app/ui-tests && node --test             # adapter desktop.js against a rebuilt shell
```

The Python tests run with Python 3.9 and newer, without network and without real Claude data. `TempHomeTestCase` gives every test its
own data folder and shields the real session logs under `~/.claude`. No test reads foreign cache files,
because `shared_caches` is empty without its own `config.json`. Without this shielding, result and
runtime depended on the machine (measured 30 Nov 2026: 7 red tests, almost 5 minutes instead of under a second; at the time
a cache path was still in the default).
