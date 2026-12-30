# Installation and troubleshooting

An agent can follow [agent-install.md](agent-install.md) step by step instead.

## Requirements

- macOS with Python 3.9+ (Xcode Command Line Tools or Homebrew). With the formula no clone and no compiler are needed.
- Claude Code with a Pro, Max or Ultra subscription, used in the terminal.
- For the Mac app: macOS 13 or newer (the login item needs `SMAppService`). With Homebrew the app comes ready built and needs nothing else. Only building it from a clone needs Rust (`rustc` 1.94.0 when the first version was built) and the Tauri command line (`cargo install tauri-cli`, 2.13.0).

## Install or update the core

There are two ways. Homebrew is the first and carries the core and the ready-built Mac app; the clone is the second, and the only one that builds the app itself.

### With Homebrew

```bash
brew install muellerei/tap/tokentempo
tokentempo setup
```

The formula puts the core under Homebrew's own folder and `tokentempo` on your `PATH`; `setup` then does what is described below, with the Homebrew folder as the [origin](../GLOSSARY.md#origin). It does not need a clone. The statusline, the hook and the collector start the core from there through the wrapper `bin/tokentempo` in the data folder, so after `brew upgrade tokentempo` the new version runs on the next call; run `tokentempo setup` again when you want the fallback copy renewed at once (while the collector runs, it is renewed on its own within 15 minutes). If the Homebrew folder is gone (`brew uninstall`), the wrapper starts the copy in the data folder. Run `tokentempo teardown` before `brew uninstall tokentempo`; if you forgot, `"$HOME/Library/Application Support/tokentempo/bin/tokentempo" teardown` still works.

The formula also carries the Mac app, built and signed by the release workflow and universal for Apple silicon and Intel. It lies inside the formula's folder as `TokenTempo.app`, and `setup` copies it to `~/Applications/TokenTempo.app` and reports `app: <path> ok`. A bundle in `~/Applications` cannot be a link into the Homebrew folder, because its path would be gone after `brew upgrade`; that is why `setup` copies it, and why you run `tokentempo setup` again after `brew upgrade tokentempo` to update the app (the app's settings and `doctor` tell you when its version differs from the core's). The formula signs nothing itself: the signature is ad hoc with the fixed identifier `io.github.muellerei.tokentempo` ([ADR 0016](adr/0016-ad-hoc-signature-with-a-fixed-identifier.md)), and `codesign --verify --deep --strict` on the installed app succeeds. A file that Homebrew downloads carries no quarantine mark (`xattr -l` shows none, on the bundle in the Homebrew folder and on the copy), so macOS does not check the app when it starts. Whoever trusts the formula trusts the app, and [ADR 0024](adr/0024-the-formula-ships-the-app-prebuilt.md) names the checks that protect the supply chain. The zip `TokenTempo-<version>-universal.zip` under Releases is the file the formula downloads; use it to check where the app comes from with `gh attestation verify` (see [architecture.md](architecture.md#release)), not as a separate way to install, because the app does nothing without the core. An app you built from a clone is replaced by the one from the formula at the next `setup`.

### From a clone

In the terminal, in the cloned folder (not from the app, macOS protects the Documents folder):

```bash
./install.sh        # runs tokentempo setup from the clone
```

`./install.sh` finds a Python and runs `tokentempo setup` from the clone, so the two are the same thing: with the core installed you can also run `"$TT" setup` (`TT` as in [Checking](#checking)), which takes the core from the origin it recorded. `setup` copies the core to `~/Library/Application Support/tokentempo/app`, writes `bin/tokentempo` and `install.json`, schedules the collector (launchd), whose first run reads the session logs in the background, and enters the statusline in `~/.claude/settings.json` (with the backup `.bak-tokentempo`; an existing statusline is chained). Run it again after every change to the core: it compares the files and writes only what changed, and says so line by line (`ok`, `unchanged`, `skipped`, `warning`, `failed`; exit code 1 on a `failed`). While names are collected, `setup` ends with a line that says that names of projects and branches are stored for up to 400 days; `tokentempo config collect_names off` switches that off (see [privacy.md](privacy.md#usage-per-hour)). `--dry-run` shows the plan and writes nothing; every line and switch is in [cli.md](cli.md#setup-and-teardown-install-and-remove).

If you use `CLAUDE_CONFIG_DIR`, run `setup` with it set: it notes the folder in `install.json`, and collector, app and every command read the session logs there, whatever their own environment says. Run `setup` again after changing it ([cli.md](cli.md#claude-codes-folder)).

The [origin](../GLOSSARY.md#origin) is the folder `setup` copies from; here it is the clone. `install.json` in the data folder remembers it. The wrapper always starts the copy, never the clone: the clone usually lies in Documents, which macOS closes to background processes.

The collector's LaunchAgent has one label per user. If a job with that label is already loaded from another plist or starts another program than this installation's wrapper (a second data folder, a test run with another `HOME` or `TOKENTEMPO_HOME`; under the same `HOME` the plist path is the same and only the program differs), `setup` leaves it alone: it loads nothing and prints `collector: kept (not ours)` with the path of the other plist (and its program, if that differs). It writes its own plist only if that is another file than the one the job was loaded from. `teardown` likewise does not unload such a job and removes only its own plist. `tokentempo setup --replace-collector` (`./install.sh --replace-collector` passes it on) replaces the other job. If `launchctl print` names neither a plist path nor a program, the job counts as yours; if it names only one of them, that one decides.

The collector appears in System Settings under "General > Login Items > Allow in the Background" as "tokentempo" (without a signature as an item of an unknown developer). Older installations show "python3" until `tokentempo setup` (or `install.sh`) runs again. The collector starts through the wrapper `bin/tokentempo` instead of directly through Python, because System Settings would otherwise show "python3". A bundle ID in the plist does not help without a team ID (measured on the app's login item), and collecting inside the app would not work without a running app.

Switches: `--no-statusline` leaves `settings.json` alone; `--guard`, `--mcp` and `--skill-link` add the guard hook, the MCP server and the skill link (next sections); `--replace-collector` takes over a collector that another installation loaded (next paragraph); `--core-only` replaces only the program files; `--dry-run` writes nothing.

## MCP server and skill for agents

After installing the core, register the server once for the user and make the skill available. `setup` does both on request, and `teardown` takes back what it wrote:

```bash
./install.sh --mcp --skill-link        # or: tokentempo setup --mcp --skill-link
```

`--mcp` runs `claude mcp add --scope user tokentempo -- <wrapper> mcp` (without `claude` on the `PATH` the step is skipped and the command is printed; an entry of that name that is not this installation's stays, `mcp: kept (not ours)`, and a second line shows its command and how to switch), `--skill-link` links `~/.claude/skills/tokentempo` to the skill in the copy. They are switches and not the default because the MCP server gives every session the project paths (see the note below). By hand the same is:

```bash
claude mcp add --scope user tokentempo -- "$HOME/Library/Application Support/tokentempo/bin/tokentempo" mcp
ln -s "$PWD/skills/tokentempo" ~/.claude/skills/tokentempo   # run in the repo folder
```

If you distribute `~/.claude` with a rollout tool, enter both steps there. The skill goes through the link or `npx skills add muellerei/tokentempo`: the MCP server could deliver it too, but Claude Code 2.1.341 asks the server for tools and resources only, never for skills (measured), so today the link is the way.

In a new Claude Code session `/mcp` then shows `tokentempo` with six tools. Purpose, tools and examples are in [mcp.md](mcp.md).
Note: `costs` and `reserve` give every connected agent the project paths and branch names of all projects in the window together with token sums (no message content). The window is 14 days unless the agent passes `days` (up to 3650). With `--scope user` this applies to every session; if you do not want that, register with `--scope project` or `local` (see [privacy.md](privacy.md)).
The server needs only the Python that the installer found (3.9 or newer), without extra packages.

## Setting up the guard

The [guard](../GLOSSARY.md#guard) is a PreToolUse hook for `Agent` in `~/.claude/settings.json`, with an absolute path and a check that
the program is there (if it is missing, the hook ends with exit 0):

```json
{"hooks": {"PreToolUse": [{"matcher": "Agent", "hooks": [{"type": "command", "timeout": 3,
  "command": "B='/Users/<user>/Library/Application Support/tokentempo/bin/tokentempo'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"}]}]}}
```

`tokentempo setup --guard` writes this entry (an equivalent one that is already there stays) and `teardown` removes it again; it does not write the permission for `budget --json` (see [agent-install.md](agent-install.md#5-optional-the-guard-and-the-permission)). If you distribute `~/.claude` with a rollout tool, enter the entry there instead. Switch off without `settings.json`:
`tokentempo config agent_guard_enabled false`. The question also appears in `bypassPermissions` mode; in
`claude -p` there is no dialog, so a hint goes to the model instead. The guard needs the PreToolUse event
for the `Agent` tool: an environment that does not pass it on to hooks runs without the guard.

## Checking

```bash
TT="$HOME/Library/Application Support/tokentempo/bin/tokentempo"
"$TT" doctor          # table, per item ok, warning or error with one sentence on how to fix it
"$TT" doctor --json   # for machines
```

`doctor` checks the hook, the permission for `budget --json` (the entry `Bash("$HOME/Library/Application Support/tokentempo/bin/tokentempo" budget --json)` in `permissions.allow`), the MCP server,
the guard, `budget.json`, the statusline, the skill link, the guard log, [Claude Code's folder](cli.md#claude-codes-folder) (is the noted one there, and does this session use it), the log retention (`cleanupPeriodDays` in Claude Code's settings), the [history](cli.md#restoring-the-history) (damaged, restored, started anew or without a current copy) and the hourly values from the logs (failed, missing or out of date), your [own entries](forecast.md#own-entries), the settings file (`config.json`) and the install record (`install.json`: origin, the core the wrapper starts, a stale copy, an app older than the core). It writes nothing, at most it creates the empty data folder (like every command). Exit code 1 on an error, otherwise 0. After
entering the hook it shows a warning until a subagent has been started in a newly started session: A session that
is already running does not know the new hook. Details: [cli.md](cli.md).

## Installing the app

The Mac app is a Tauri shell (Tauri 2.13.0) around the interface `app/ui/index.html`. It needs the installed
core (see above) and calls it only through `tokentempo json`, `collect --force`, `collect --forget-names` and `config`. With Homebrew it is already installed by `tokentempo setup` (see above), and nothing here is needed. From a clone it is built locally, which needs Rust and the Tauri command line:

```bash
app/build.sh     # run in the repo folder
```

`app/build.sh` builds `TokenTempo.app`, quits a running instance and copies the app to
`~/Applications/TokenTempo.app`. A failed build leaves the installed bundle in place. If the staged bundle cannot be moved into place, the script restores the previous bundle or prints its saved path if restoration also fails. After a successful install, start it by
double-click or `open ~/Applications/TokenTempo.app`; the version is in the settings. After a
change to `app/ui/index.html` running `app/build.sh` again is enough.

If the core is already installed, `app/build.sh` also replaces its program files (`./install.sh --core-only`, the same as `tokentempo setup --core-only`), so the app never calls an older core. Data, settings, the collector and the statusline stay as they are. Without an installed core nothing is installed; use the installer above. `./install.sh --core-only` can also be run by hand.

The app is a copy in `~/Applications`; `tokentempo setup` renews it when the origin holds a built bundle. If the app's version differs from the core's, the app's settings and `doctor` say: run `tokentempo setup` to update the app. The app also compares the schema version of `json` with the one it knows and asks for the same when the core is newer.

- **Start only from `~/Applications`.** From another folder (such as `/private/tmp`) macOS rejects notifications without
  asking (measured with Tauri and with a Swift counter-check, both the same). So test notifications only from the app in `~/Applications`.
- **Permission:** after the first start macOS asks whether the app may send notifications. Choose "Options > Allow": a click on the question itself opens System Settings, where you can allow them too. An update keeps the permission (measured with a test app).
- **Dock badge:** It needs that permission and does not show before you give it. If it is still missing, switch on "Badge app icon" under System Settings > Notifications > TokenTempo.
- **Login:** At the first start the app switches "Launch at login" on; switching it off is possible in the settings. The entry appears in System Settings under "General > Login Items" as "TokenTempo".
- **If the core is missing,** the app shows sample data and the terminal commands for the installer (`./install.sh` in the clone, or `tokentempo setup`). It sets nothing up
  from inside the app (macOS protects the Documents folder).

The interface used to be a Claude artifact in the Claude desktop app. That route has been replaced. If you still have the artifact
installed, quit and uninstall it before the first start of the Mac app (the app lives under
`~/Applications/Claude Apps/TokenTempo.app`). Two interfaces at the same time would give double menu bar items,
double notifications and double queries.

## Uninstalling

With Homebrew run `tokentempo teardown` first (`--purge` as below), then `brew uninstall tokentempo`. In the cloned folder, or from anywhere with the installed program (`"$TT"` as in [Checking](#checking)):

```bash
./uninstall.sh          # data stays; same as: tokentempo teardown
./uninstall.sh --purge  # delete everything; same as: tokentempo teardown --purge
```

`uninstall.sh` runs `tokentempo teardown` from the installed copy (so it works without the clone). `teardown` quits a running Mac app, removes the recorded installation entries, and asks the app to unregister its login item with `--unregister-login-item`. If it cannot unregister the item, follow the warning and remove it in System Settings > General > Login Items. `--dry-run` shows what it would remove. With `--purge` it also deletes the data folder (only if it holds `install.json` or the usage history, otherwise `data: failed` and nothing is removed), `~/Applications/TokenTempo.app` and the
app's own data (`io.github.muellerei.tokentempo` under `Application Support` with the marker for the first start and the remembered window size and position in `window.json`, the same name under `WebKit` and `Caches`, and
`~/Library/Preferences/io.github.muellerei.tokentempo.plist`; together they hold the display settings and the position
of the menu bar item as well). The closing lines name the deleted locations. If the collector cannot be unloaded, teardown keeps the LaunchAgent plist, program files and install record and exits with an error so you can retry. The MCP entry, the skill link and the guard hook that `setup` wrote (`--mcp`, `--skill-link`, `--guard`) go with it; an entry you made by hand, or one a rollout tool wrote, stays (`kept (not ours)`) and you take it back yourself (the same holds for a collector that another installation loaded):

```bash
claude mcp remove --scope user tokentempo
rm ~/.claude/skills/tokentempo   # only the link (without a trailing slash), not the folder in the repo
```

The guard is the `PreToolUse` entry with the matcher `Agent` whose command calls `tokentempo guard`: remove it from
`~/.claude/settings.json`, with a rollout tool there. If it stays, it does no harm: If the
program is missing, the hook ends with exit 0. Without removing it from the settings it can also be switched off with
`tokentempo config agent_guard_enabled false` (as long as the core is still installed).

### Without Python

If Homebrew went together with its Python before `tokentempo teardown` ran, and the Command Line Tools are not installed, the program cannot start: every call ends with `tokentempo: no Python 3.9+ found, run tokentempo setup` and exit code 127, and the statusline stays empty. Either install a Python again (`brew install python` or `xcode-select --install`) and run `"$TT" teardown` as above, or remove the parts by hand, in the order `teardown` uses:

1. Quit the Mac app, if it runs: `osascript -e 'quit app id "io.github.muellerei.tokentempo"'`.
2. In `~/.claude/settings.json` remove `statusLine`, whose command calls `.../tokentempo/bin/tokentempo statusline`. If `setup` had chained an earlier statusline, its command is in `~/Library/Application Support/tokentempo/config.json` under `chain_statusline_command` and can go back into `statusLine`.
3. In the same file remove the guard hook described above.
4. The MCP entry and the skill link, if `setup` wrote them:
   ```bash
   claude mcp remove --scope user tokentempo   # only if setup ran with --mcp
   rm ~/.claude/skills/tokentempo              # only if setup ran with --skill-link
   ```
5. The collector:
   ```bash
   launchctl bootout gui/$(id -u)/io.github.muellerei.tokentempo.collector
   rm ~/Library/LaunchAgents/io.github.muellerei.tokentempo.collector.plist
   ```
6. Last, delete `~/Applications/TokenTempo.app` and the data folder `~/Library/Application Support/tokentempo` (it holds the usage history; keep it if you want to install again). If the app's login item is still listed, remove it in System Settings > General > Login Items.

## Troubleshooting

| Problem | Cause and solution |
|---|---|
| `tokentempo: no Python 3.9+ found` and exit code 127 | None of the Pythons the wrapper tries is there any more (Homebrew's, then the system's). Install one again and run `tokentempo setup`, or remove tokentempo by hand as in [Without Python](#without-python). |
| App shows sample data and a terminal command | The core is not installed or `bin/tokentempo` is missing. Run `tokentempo setup` or `./install.sh` in the terminal (see above). |
| No badge on the Dock icon | Allow notifications under System Settings > Notifications > TokenTempo and switch on "Badge app icon" there; in the app's settings the badge must not be set to "Off". |
| No notification on a change to "ease off" | The app's settings say when macOS reports no permission: allow notifications under System Settings > Notifications > TokenTempo. The app must run from `~/Applications`; under `/private/tmp` macOS rejects notifications. |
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
