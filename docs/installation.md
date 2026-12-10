# Installation and troubleshooting

An agent can follow [agent-install.md](agent-install.md) step by step instead.

## Requirements

- macOS with Python 3.9+ (Xcode Command Line Tools or Homebrew).
- Claude Code with a Pro, Max or Ultra subscription, used in the terminal.
- For the Mac app: macOS 13 or newer (the login item needs `SMAppService`), Rust (`rustc` 1.94.0 when the first version was built) and the Tauri command line (`cargo install tauri-cli`, 2.13.0). The app is built locally, not distributed.

## Install or update the core

In the terminal, in the cloned folder (not from the app, macOS protects the Documents folder):

```bash
./install.sh --no-swiftbar
```

The script copies the core to `~/Library/Application Support/tokentempo/app`, creates `bin/tokentempo`, builds the cold start from the session logs, schedules the collector (launchd) and enters the statusline in `~/.claude/settings.json` (with the backup `.bak-tokentempo`; an existing statusline is chained). Run it again after every change to the core.

The collector appears in System Settings under "General > Login Items > Allow in the Background" as "tokentempo" (without a signature as an item of an unknown developer). Older installations show "python3" until `install.sh` runs again. The collector starts through the wrapper `bin/tokentempo` instead of directly through Python, because System Settings would otherwise show "python3". A bundle ID in the plist does not help without a team ID (measured on the app's login item), and collecting inside the app would not work without a running app.

Options: `--no-statusline`, `--no-swiftbar` (without this option the SwiftBar plugin is set up if SwiftBar is present).

## MCP server and skill for agents

After installing the core, register the server once for the user and make the skill available. If you distribute
`~/.claude` with a rollout tool, enter both steps there:

```bash
claude mcp add --scope user tokentempo -- "$HOME/Library/Application Support/tokentempo/bin/tokentempo" mcp
ln -s "$PWD/skills/tokentempo" ~/.claude/skills/tokentempo   # run in the repo folder
```

In a new Claude Code session `/mcp` then shows `tokentempo` with six tools. Purpose, tools and examples are in [mcp.md](mcp.md).
Note: `costs` and `reserve` give every connected agent the project paths and branch names of all projects in the window together with token sums (no message content). With `--scope user` this applies to every session; if you do not want that, register with `--scope project` or `local` (see [privacy.md](privacy.md)).
The server needs only the Python that the installer found (3.9 or newer), without extra packages.

## Setting up the guard

The [guard](../GLOSSARY.md#guard) is a PreToolUse hook for `Agent` in `~/.claude/settings.json`, with an absolute path and a check that
the program is there (if it is missing, the hook ends with exit 0):

```json
{"hooks": {"PreToolUse": [{"matcher": "Agent", "hooks": [{"type": "command", "timeout": 3,
  "command": "B='/Users/<user>/Library/Application Support/tokentempo/bin/tokentempo'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"}]}]}}
```

If you distribute `~/.claude` with a rollout tool, enter the entry there. Switch off without `settings.json`:
`tokentempo config agent_guard_enabled false`. The question also appears in `bypassPermissions` mode; in
`claude -p` there is no dialog, so a hint goes to the model instead. Under OMP the guard does not run,
because the bridge passes on no Agent event.

## Checking

```bash
TT="$HOME/Library/Application Support/tokentempo/bin/tokentempo"
"$TT" doctor          # table, per item ok, warning or error with one sentence on how to fix it
"$TT" doctor --json   # for machines
```

`doctor` checks the hook, the permission for `budget --json` (the entry `Bash("$HOME/Library/Application Support/tokentempo/bin/tokentempo" budget --json)` in `permissions.allow`), the MCP server,
the guard, `budget.json`, the statusline, the skill link and the guard log. It writes nothing, at most it creates the empty data folder (like every command). Exit code 1 on an error, otherwise 0. After
entering the hook it shows a warning until a subagent has been started in a newly started session: A session that
is already running does not know the new hook. Details: [cli.md](cli.md).

## Installing the app

The Mac app is a Tauri shell (Tauri 2.13.0) around the interface `app/ui/index.html`. It needs the installed
core (see above), calls it only through `tokentempo json`, `collect --force` and `config`, and is built locally:

```bash
app/build.sh     # run in the repo folder
```

`app/build.sh` builds `TokenTempo.app`, quits a running instance and copies the app to
`~/Applications/TokenTempo.app`. On an error it aborts and the installed app stays unchanged. Then start it by
double-click or `open ~/Applications/TokenTempo.app`; the version is in the settings. After a
change to `app/ui/index.html` running `app/build.sh` again is enough.

If the core is already installed, `app/build.sh` also replaces its program files (`./install.sh --core-only`), so the app never calls an older core. Data, settings, the collector and the statusline stay as they are. Without an installed core nothing is installed; use the installer above. `./install.sh --core-only` can also be run by hand.

- **Start only from `~/Applications`.** From another folder (such as `/private/tmp`) macOS rejects notifications without
  asking (measured with Tauri and with a Swift counter-check, both the same). So test notifications only from the app in `~/Applications`.
- **Dock badge:** If it is missing, switch on "Badge app icon" under System Settings > Notifications > TokenTempo.
- **Login:** At the first start the app switches "Launch at login" on; switching it off is possible in the settings. The entry appears in System Settings under "General > Login Items" as "TokenTempo".
- **If the core is missing,** the app shows sample data and the terminal command for the installer. It sets nothing up
  from inside the app (macOS protects the Documents folder).
- **The SwiftBar plugin stays optional.** If it runs next to the app, there are two menu bar items (see
  `--no-swiftbar` of the installer).

The interface used to be a Claude artifact in the Claude desktop app. That route has been replaced. If you still have the artifact
installed, quit and uninstall it before the first start of the Mac app (the app lives under
`~/Applications/Claude Apps/TokenTempo.app`). Two interfaces at the same time would give double menu bar items,
double notifications and double queries.

## Uninstalling

In the cloned folder:

```bash
./uninstall.sh          # data stays
./uninstall.sh --purge  # delete everything
```

`uninstall.sh` quits a running Mac app, removes what `install.sh` created, and always the Mac app's login item
(it is registered with the system; the app unregisters itself with `--unregister-login-item`). With `--purge` it also deletes `~/Applications/TokenTempo.app` and the
app's own data (`io.github.muellerei.tokentempo` under `Application Support`, `WebKit` and `Caches`, and
`~/Library/Preferences/io.github.muellerei.tokentempo.plist`: marker for the first start, display settings and the position
of the menu bar item). The closing message names both. You set up the MCP server, the skill link and the guard by hand
(see above), so you also take them back by hand:

```bash
claude mcp remove --scope user tokentempo
rm ~/.claude/skills/tokentempo   # only the link (without a trailing slash), not the folder in the repo
```

The guard is the `PreToolUse` entry with the matcher `Agent` whose command calls `tokentempo guard`: remove it from
`~/.claude/settings.json`, with a rollout tool there. If it stays, it does no harm: If the
program is missing, the hook ends with exit 0. Without removing it from the settings it can also be switched off with
`tokentempo config agent_guard_enabled false` (as long as the core is still installed).

## Troubleshooting

| Problem | Cause and solution |
|---|---|
| App shows sample data and a terminal command | The core is not installed or `bin/tokentempo` is missing. Run the installer in the terminal (see above). |
| No badge on the Dock icon | Switch on System Settings > Notifications > TokenTempo > "Badge app icon"; in the app's settings the badge must not be set to "Off". |
| No notification on a change to "ease off" | The app must run from `~/Applications`; under `/private/tmp` macOS rejects notifications. |
| A second open starts nothing new | Intended: The app runs only once, a second start brings the window of the running instance to the front. |
| No item in the menu bar | A menu bar manager (Ice, Bartender, Hidden Bar, the "<" arrow) hides it: expand it and drag it to the right with `⌘` held. On notch MacBooks surplus items disappear behind the camera; "symbol only" saves space. The state is in the settings. |
| Values outdated | New values arrive after an answer in a Claude Code session in the terminal. Restart sessions that were started before the installation. |
| Statusline shows a higher value than the app | Several sessions; fixed by the "rising only" rule (reinstall the core from 29 Nov on). |
| Jump from 0 to X in the curve | The measurement began in the middle of the week; since 29 Nov the start is estimated and marked. |

Useful commands:

```bash
cat ~/Library/Application\ Support/tokentempo/state.json
"$HOME/Library/Application Support/tokentempo/bin/tokentempo" json | head -c 600
tail -n 20 ~/Library/Application\ Support/tokentempo/logs/collector.log
```
