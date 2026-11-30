# TokenTempo

Shows how much of your Claude subscription limit (Pro, Max, Ultra) you have used, compared with how much of the
limit window has passed, right in the macOS menu bar. It forecasts where you will land at the next reset and learns
your weekly rhythm over time.

```
↗ 42 % ▸ 78 %
```

*42 % of the weekly limit used, about 78 % expected at the reset, room to spare.*

German documentation (decisions, data sources, forecast logic, troubleshooting): [docs/README.md](docs/README.md).

## Features

- **Fair pace.** The target is based on your learned weekly rhythm instead of the clock, so nights and weekends
  do not count as working time.

- **Weekly limit and 5-hour window.** The 5-hour window is shown only when your plan has one.
- **Direction status shown as arrow and word, not by color alone.** It is based on the pace factor (what still
  fits into the limit ÷ what you will probably still use):
  - `↗ room to spare` (1.25 or more)
  - `→ on pace` (1 to 1.25)
  - `↘ ease off` (below 1)
  - `■ limit reached`
- **Pace bar.** One bar shows the usage (solid), the fair-pace target (tick) and the forecast at the reset
  (hatched).
- **Learns from day one and keeps improving.** On first start, TokenTempo rebuilds a rough weekly rhythm from your
  local Claude Code session logs (`~/.claude/projects/**/*.jsonl`, last 12 weeks). Every real week it observes
  then counts more than the log estimate, and the detail view shows the forecast confidence instead of fixed stages.
  After 5 observed weeks it also shows a backtested accuracy figure.
- **Privacy of the session-log scan.** Only timestamps and token counts are read. Message content is never stored;
  the result is a list of hourly activity values in `session_history.json`.
- **Detail view** with the weekly curve, daily budget, pace, previous weeks and an hour-by-weekday heat map.
- **Uses no tokens and needs no configuration.** It runs fully deterministically.
- **Data-sparing.** History is written only when the usage actually changes, polling backs off when nothing
  changes, and nothing is polled while the Mac is idle. All data stays local.

## How it gets the data

| Priority | Source | Notes |
|---|---|---|
| Main | Claude Code statusline (`rate_limits` in the statusline JSON) | Official, no extra requests. Updates while you use Claude Code. |
| Fallback 1 (opt-in) | `GET https://api.anthropic.com/api/oauth/usage` with Claude Code's OAuth token from the Keychain | Undocumented, rate limited, may change. Read only. Off by default. |
| Fallback 2 | Last known value | Always available. The age of the data is shown. |

The OAuth token is never refreshed by this tool. If it has expired, the fallback waits until Claude Code refreshes
it.

> **Note on terms of service:** Anthropic does not allow subscription OAuth tokens to be used by third-party tools.
> Fallback 1 only reads usage numbers and does not run any model requests, but it is still not an officially supported
> use. That is why it is off by default. Enable it at your own discretion.

## Requirements

- macOS with Python 3.9+ (Xcode Command Line Tools or Homebrew Python)
- [Claude Code](https://code.claude.com) signed in with a Claude subscription
- [SwiftBar](https://github.com/swiftbar/SwiftBar) for the menu bar (`brew install --cask swiftbar`)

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
./uninstall.sh --purge   # deletes everything
```

## Development

```bash
cd tests && python3 -m unittest
```

The code uses only the Python standard library and stays compatible with Python 3.9.
