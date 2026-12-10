# tokentempo

Shows how much of your Claude subscription limit (Pro, Max, Ultra) you have used, compared with how much of the
limit window has passed, right in the macOS menu bar. It forecasts where you will land at the next reset and learns
your weekly rhythm over time.

```
↗ 42 % ▸ 78 %
```

*42 % of the weekly limit used, about 78 % expected at the reset, room to spare.*

The menu bar item, the window, the Dock badge and the notifications come from the Mac app in [`app/`](app/README.md), a
small Tauri shell around the interface. It only reads what `tokentempo json` returns and makes no network connection. Build
it with `app/build.sh`.

Terms such as factor, level, band and guard are defined in [GLOSSARY.md](GLOSSARY.md).

Documentation (decisions, data sources, forecast logic, troubleshooting): [docs/README.md](docs/README.md).

## Features

- **[Fair pace](GLOSSARY.md#fair-pace).** The target is based on your learned weekly rhythm instead of the clock, so nights and weekends
  do not count as working time.

- **Weekly limit and 5-hour window.** The 5-hour window is shown only when your plan has one.
- **Direction status shown as arrow and word, not by color alone.** It is the [level](GLOSSARY.md#level) of the
  [factor](GLOSSARY.md#factor):
  - `↗ room to spare` (1.25 or more)
  - `→ on pace` (1 to 1.25)
  - `↘ ease off` (below 1)
  - `■ limit reached`
- **Pace bar.** One bar shows the usage (solid), the fair-pace target (tick) and the forecast at the reset
  (hatched).
- **Learns from day one and keeps improving.** On first start, tokentempo rebuilds a rough weekly rhythm from your
  local Claude Code session logs (`~/.claude/projects/**/*.jsonl`, last 12 weeks; the [cold start](GLOSSARY.md#cold-start)). A week you
  measured counts more than the log estimate, and it counts for the hours it was measured, even if tracking began
  mid-week. The detail view puts it in one sentence: where you most likely land at the reset and where in the worst
  case. The forecast is a [blend](GLOSSARY.md#blend) of what earlier weeks still added and the share you have reached so far, and the band
  gets tighter with every measured day because a daily [benchmark](GLOSSARY.md#benchmark) replays each rule on your own weeks. How the forecast improves week by week:
  [docs/forecast.md](docs/forecast.md#how-the-forecast-gets-better-with-every-week).
- **Privacy of the session-log scan.** Only timestamps, token counts, model, git branch (`gitBranch`), the
  subagent flag (`isSidechain`) and the working directory (`cwd`) are read, never message content. For the cost
  report it also reads `agentType` and `toolUseId` from subagent `meta.json` files and the guard log, never the task
  text. The rhythm is stored as hourly activity values in `session_history.json`.
- **Detail view** with the weekly curve, daily budget, pace, previous weeks and an hour-by-weekday heat map.
- **Uses no tokens and needs no configuration.** It runs fully deterministically.
- **Data-sparing.** History is written only when the usage actually changes, polling backs off when nothing
  changes, and nothing is polled while the Mac is idle. All data stays local.

## For agents

Agents can read the budget and steer their model choice by it. Details: [docs/cli.md](docs/cli.md),
[docs/installation.md](docs/installation.md).

- **`tokentempo budget --json`** prints the budget: per window used, forecast, factor and level, plus the flags
  [`decision_allowed`](GLOSSARY.md#decision-allowed) and [`upgrade_allowed`](GLOSSARY.md#upgrade-allowed). Without fresh data its status is
  `unknown`; readers then do not intervene.
- **[MCP server](GLOSSARY.md#mcp-server) `tokentempo mcp`** (read only) offers `budget_status`, `costs`, `baseline_compare`, `reserve`, `rhythm` and `guard_stats`. The skill in
  `skills/tokentempo/` tells agents how to read them. Details: [docs/mcp.md](docs/mcp.md).
- **[Guard](GLOSSARY.md#guard) `tokentempo guard`** is a PreToolUse hook for the `Agent` tool. It only asks or adds a hint when the
  budget is tight, never forbids, fails open on any error, and can be switched off with
  `tokentempo config agent_guard_enabled false`.
- **`tokentempo guard-stats`** shows how often the guard did nothing, hinted or asked at subagent starts (7 to 35 days).
- **`tokentempo doctor`** checks the setup (hook, permission, MCP server, statusline, skill link, budget file, guard log), read only; exit 1 on an error.
- **`tokentempo costs --compare-baseline`** shows the current model family shares next to the baseline recorded with `costs --baseline`.
- **`tokentempo costs`** shows token costs per project, branch and role. `budget --reserve PERCENT` and
  `budget --reserve-like BRANCH` show the pace factor after a planned or feature-like use.

## How it gets the data

| Priority | Source | Notes |
|---|---|---|
| Main | Claude Code statusline (`rate_limits` in the statusline JSON) | Official, no extra requests. Updates while you use Claude Code. |
| Fallback 1 (opt-in) | `GET https://api.anthropic.com/api/oauth/usage` with Claude Code's OAuth token from the Keychain | Undocumented, rate limited, may change. Read only. Off by default. |
| Fallback 2 | Last known value | Always available. The age of the data is shown. |

Optionally, if another statusline script already queries the usage endpoint and stores the raw response in a file,
tokentempo can read that file instead of asking again: `tokentempo config shared_caches <path>` (comma separated for
several files, empty by default). The file must hold the endpoint's JSON: `five_hour` and `seven_day`, each with
`utilization` and `resets_at`. It is only read, never written.

The OAuth token is never refreshed by this tool. If it has expired, the fallback waits until Claude Code refreshes
it.

> **Note on terms of service:** Anthropic does not allow subscription OAuth tokens to be used by third-party tools.
> Fallback 1 only reads usage numbers and does not run any model requests, but it is still not an officially supported
> use. That is why it is off by default. Enable it at your own discretion.

## Requirements

- macOS with Python 3.9+ (Xcode Command Line Tools or Homebrew Python)
- [Claude Code](https://code.claude.com) signed in with a Claude subscription
- For the Mac app: Rust and `cargo install tauri-cli`, then `app/build.sh` (see [app/README.md](app/README.md))
- Optional: [SwiftBar](https://github.com/swiftbar/SwiftBar) as an alternative menu bar plugin (`brew install --cask swiftbar`)

## Install

```bash
git clone <this repository> && cd tokentempo
./install.sh
```

The installer does four things:

1. It copies the app to `~/Library/Application Support/tokentempo/`.
2. It registers a launchd agent that runs every 15 minutes and backs off on its own.
3. It sets the statusline in `~/.claude/settings.json`. A backup is written first, and an existing statusline is kept
   and chained.
4. It adds the SwiftBar plugin.

Options: `--no-statusline`, `--no-swiftbar`.

Then build and start the Mac app (it needs the installed core):

```bash
app/build.sh        # installs ~/Applications/TokenTempo.app
open ~/Applications/TokenTempo.app
```

### Settings

```bash
BIN="$HOME/Library/Application Support/tokentempo/bin/tokentempo"
"$BIN" config api_fallback on        # enable fallback 1
"$BIN" config bar_mode quiet         # compact | full | quiet (symbol only unless there is a warning)
"$BIN" config language en            # auto | de | en
```

## Uninstall

```bash
./uninstall.sh           # keeps the usage history
./uninstall.sh --purge   # deletes everything, including the Mac app
```

`uninstall.sh` quits a running Mac app and always removes its login item; `--purge` also deletes `~/Applications/TokenTempo.app` and the
app's own data.

## Development

```bash
cd tests && python3 -m unittest
cd app/src-tauri && cargo test     # shell of the Mac app
cd app/ui && node --test           # adapter of the Mac app
```

The core uses only the Python standard library and stays compatible with Python 3.9.
