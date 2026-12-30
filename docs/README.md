# tokentempo: documentation

tokentempo shows on your Mac how much of your Claude weekly limit (and, if there is one, the 5-hour window) you have used, compared with the time that has passed. It forecasts where you will land at the reset and gives a direction: room to spare, on pace, or ease off. Terms such as factor, level, band and guard are defined once, in the [glossary](../GLOSSARY.md).

Mac app with Tauri 2.13.0 (the app version is shown in the app's settings, in the code it is `APP_VERSION` in `app/ui/index.html`) · core in Python (standard library only)

## Contents

| Document | What it covers |
|---|---|
| [features.md](features.md) | What the app can do: window, menu bar, detail view, Dock, notifications, login |
| [data-sources.md](data-sources.md) | Where the numbers come from, the main source and the fallbacks |
| [forecast.md](forecast.md) | Fair pace, learning from the history, blend of amount and share, band, benchmark, cold start, estimates |
| [accuracy.md](accuracy.md) | Case study: how well the forecast hit on nine real weeks, day by day, against a straight-line estimate |
| [design.md](design.md) | Design decisions: symbol and text instead of color, bar with three values, arrows |
| [settings.md](settings.md) | All settings in the app and in the core |
| [privacy.md](privacy.md) | What is read, stored and never sent, plus known limits |
| [installation.md](installation.md) | Installing the core and the Mac app, update, uninstall, troubleshooting |
| [agent-install.md](agent-install.md) | Step-by-step guide for an agent that installs tokentempo and checks it with `doctor` |
| [architecture.md](architecture.md) | How the code (core and Mac app) and the files are laid out, technology stack |
| [cli.md](cli.md) | Command line, fields of `json` (the contract between core and Mac app), schema of `budget.json` for agents and of `benchmark.json` |
| [mcp.md](mcp.md) | MCP server for agents: what it is for, registration, tools, examples |
| [adr/](adr/) | Architecture decisions: why something is built the way it is, with the rejected alternatives |
| [images/](images/) | Banner, the drawn week curve, the app screenshot used in the README, and the chart of the accuracy case study |

## One sentence per part

- **Core** (`src/tokentempo`): collects the values, stores the history, computes the forecast, delivers JSON.
- **Statusline hook**: Claude Code calls it after every answer; it writes the current limits to a local file.
- **Collector** (launchd, every 15 minutes): queries the sources only when the statusline has delivered nothing for a while, keeps the usage per hour from the session logs, and once a day computes the forecast benchmark.
- **Mac app** (`app/`, a Tauri shell around `app/ui/index.html`): window, menu bar item, Dock badge, notifications, settings. It reads only what the core delivers through `tokentempo json` and has no network connection. Details: [app/README.md](../app/README.md).
