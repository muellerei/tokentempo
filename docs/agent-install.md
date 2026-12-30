# Installing tokentempo (guide for agents)

This guide is for an agent that installs tokentempo on a Mac for a user and starts with no knowledge of the project. Work through the steps in order. Every step gives the command and what you should see. If something is missing or a step fails, say so to the user and stop at that point. Do not install missing tools or change settings on your own, except where a step says so.

There are two ways to get the core: Homebrew first, a clone second. Use Homebrew if `brew --version` works. The clone is for development and for building the Mac app yourself; with Homebrew the app comes ready built. Everything happens in the user's account. `tokentempo setup` (which `install.sh` runs) writes to `~/Library/Application Support/tokentempo`, `~/Library/LaunchAgents`, `~/Applications` (the app: from the formula, or from a clone you built) and `~/.claude/settings.json` (the statusline entry, with a backup). The MCP server, the guard hook and the skill link are written only when you pass `--mcp`, `--guard` and `--skill-link`; the user decides on those. Terms such as [guard](../GLOSSARY.md#guard) and factor are defined in the [glossary](../GLOSSARY.md). Background and options: [installation.md](installation.md).

With the clone the program is not on `PATH`; with Homebrew `tokentempo` is, but the commands below use the installed program in the data folder either way. In every command below `TT` stands for it:

```bash
TT="$HOME/Library/Application Support/tokentempo/bin/tokentempo"
```

If each of your shell calls starts fresh, `TT` is gone in the next call. Set it again at the start of every call, or write the full path.

## 1. Check the prerequisites

```bash
sw_vers -productVersion      # 13 or newer, for example 15.7.3
claude --version             # for example 2.1.341 (Claude Code)
brew --version               # for example Homebrew 7.0.21; if it fails, use the clone (step 2)
git --version                # only for the clone, for example git version 2.56.1
```

You also need Python 3.9 or newer. `tokentempo setup` (through `install.sh`) looks for it in `/opt/homebrew/bin/python3`, `/usr/local/bin/python3` and `/usr/bin/python3` (the Xcode Command Line Tools provide the last one) and stops with a message if none fits.

A Claude Code subscription (Pro, Max or Ultra) cannot be checked by a command. Ask the user if you do not know.

Only if the user builds the Mac app from a clone. The Homebrew formula brings the app ready built, so with Homebrew skip these checks (no Rust, no `tauri-cli`):

```bash
rustc --version              # for example rustc 1.94.0
cargo tauri --version        # for example tauri-cli 2.13.0
df -h .                      # free space; the Rust build folder reached 8.8 GB in one build
```

If `cargo tauri` is missing, the fix is `cargo install tauri-cli`. If Rust is missing, tell the user to install it. Do either only after the user agrees. The app is optional; the core, the statusline and the agent tools work without it. Do not install Rust for the Homebrew route.

Expected: every command prints a version. Report anything missing before you go on.

## 2. Install

With Homebrew:

```bash
brew install muellerei/tap/tokentempo
tokentempo setup --dry-run     # shows the plan and writes nothing
```

Without Homebrew, or to build the Mac app yourself, clone instead. `./install.sh` runs `tokentempo setup` from the clone. Run it in a terminal, in the clone, not from inside an app (macOS protects the Documents folder from background processes). Look first at what it would do; this writes nothing:

```bash
git clone https://github.com/muellerei/tokentempo.git
cd tokentempo
./install.sh --dry-run     # tokentempo setup --dry-run
```

Then install. `setup` copies the core, schedules the collector with launchd (its first run reads the Claude Code session logs in the background, which can take minutes) and enters the statusline in `~/.claude/settings.json`. If a statusline is already there, it is kept and chained. Before it first changes `settings.json`, it saves the file as `settings.json.bak-tokentempo`; later runs keep that backup, so it holds the state before tokentempo touched the file. Use `--no-statusline` to leave `settings.json` alone.

```bash
tokentempo setup           # with Homebrew
./install.sh               # from the clone: tokentempo setup
```

Expected output, one line per step, in this order (paths shortened):

```text
python: /opt/homebrew/bin/python3 ok
origin: /Users/<user>/<clone> ok
copy: /Users/<user>/Library/Application Support/tokentempo/app ok
wrapper: /Users/<user>/Library/Application Support/tokentempo/bin/tokentempo ok
record: /Users/<user>/Library/Application Support/tokentempo/install.json ok
collector: ok
history: skipped (the first run of the collector builds it in the background)
statusline: ok
app: skipped (no app built)

Done. Use Claude Code once; the statusline shows your usage after the first answer.
Optional fallback via the undocumented usage endpoint: "/Users/<user>/Library/Application Support/tokentempo/bin/tokentempo" config api_fallback on
Names of projects and branches are stored for up to 400 days. To switch this off: tokentempo config collect_names off
```

Tell the user what the last line says: the names stay on this Mac, and they can switch the storing off. It is missing when `collect_names` is already off.

With Homebrew the `origin` line names the Homebrew folder (`/opt/homebrew/Cellar/tokentempo/<version>/libexec`) instead of the clone. With the same inputs, a second run of `tokentempo setup` leaves the installed files intact. Optional steps can still say `skipped`. The exit code is 1 if any line says `failed`. Warnings and failures go to stderr. If the collector line reads `warning (could not schedule the collector, run setup once from Terminal)`, run `tokentempo setup` once more from a terminal window (`./install.sh` in a clone). Everything else still works without the collector, but the budget then updates only when a Claude Code session is open.

With Homebrew the app is already there: `tokentempo setup` copies the ready-built `TokenTempo.app` to `~/Applications` and the last line reads `app: /Users/<user>/Applications/TokenTempo.app ok` instead of `app: skipped (no app built)` (after `brew upgrade tokentempo`, run `tokentempo setup` again to update it). The app is signed ad hoc and not notarized; a file Homebrew downloads carries no quarantine mark, so macOS does not check it. Tell the user once that whoever trusts the formula trusts the app. Building the app from the clone (only on request, needs Rust and `tauri-cli`):

```bash
app/build.sh
```

It builds the app, refreshes the core if its wrapper is already installed (`tokentempo setup --core-only`), and copies the app bundle to `~/Applications`. A successful run ends with `Installed:` and the app's path. A failed build leaves the installed bundle in place. If the final move fails, the script restores the previous bundle or prints its saved path if restoration also fails.

## 3. Register the MCP server and link the skill

Both are recommended, and `doctor` warns without them. Ask the user once whether to do both. If you cannot ask, do not register anything and say in your report that the MCP server and the skill link are still open: they are the user's decision. Two switches of `setup` do it:

```bash
tokentempo setup --mcp --skill-link      # in the clone: ./install.sh --mcp --skill-link
```

The skill needs the link: Claude Code 2.1.341 does not ask MCP servers for skills (measured), so the server alone does not deliver it. By hand the same is:

```bash
claude mcp add --scope user tokentempo -- "$TT" mcp
mkdir -p ~/.claude/skills
ln -s "$PWD/skills/tokentempo" ~/.claude/skills/tokentempo   # run in the clone
```

`--scope user` makes the server available in every project. The `costs` and `reserve` tools show every connected agent the project paths and branch names of the window with token sums (14 days unless the agent passes `days`, up to 3650), but no message content. If the user does not want that in every session, use `--scope project` or `--scope local` instead ([privacy.md](privacy.md)).

The MCP server shows up in a Claude Code session that starts after this step (`/mcp` lists `tokentempo` with six tools). `doctor` in the next step is the check that works in the current session.

## 4. Check with `doctor`

```bash
"$TT" doctor
"$TT" doctor --json     # for machines: per check id, status, code, message and, unless ok, fix
```

`doctor` reads only and changes nothing. The exit code is 0 when there are no errors, 1 when at least one check is an error. Warnings do not change the exit code. Output on a Mac with the core, statusline and skill link in place and no hook, permission or MCP server yet (English). The table follows the setting `language`, which is `auto` by default and then follows the system, so a Mac set to German prints German. To compare with the text here, run `"$TT" config language en`, and `"$TT" config language auto` afterwards to go back:

```text
Check                     Status   Finding
------------------------  -------  ----------------------------------------------------------------------------
Hook for Agent            warning  No PreToolUse hook with the matcher Agent that calls tokentempo guard.
Permission budget --json  warning  No permission for tokentempo budget --json in permissions.allow.
MCP server                warning  No MCP server tokentempo registered.
Guard switched on         ok       agent_guard_enabled is on.
budget.json               warning  The last observation is older than 30 minutes, the budget counts as unknown.
Statusline                ok       The statusline calls tokentempo.
Skill link                ok       The link ~/.claude/skills/tokentempo points to a skill.
Guard log                 ok       No entry yet.
Log retention             ok       cleanupPeriodDays is 90: the logs cover the cold start.
Usage per hour            ok       The usage per hour is current.
Own entries               ok       Your own entries are readable or there are none.
Settings                  ok       Nothing wrong with config.json, or there is none.
Install record            ok       install.json found (origin: clone, core started: copy, Python: /usr/bin/python3).
Claude Code folder        ok       Read from /Users/<user>/.claude.

To fix:
- Hook for Agent: Optional: add the hook to settings.json if you want the guard (...).
- Permission budget --json: Add the entry from docs/installation.md to permissions.allow, otherwise Claude Code asks on every call.
- MCP server: claude mcp add --scope user tokentempo -- <program> mcp (docs/installation.md).
- budget.json: Check statusline and collector (tokentempo collect --force).

Works, with warnings.
```

After step 3 the MCP line is `ok`. The exit code in this state is 0.

What each check means and what to do:

| Check | What it looks at | If it is not `ok` |
|---|---|---|
| `hook` | A `PreToolUse` hook with the matcher `Agent` in `~/.claude/settings.json` calls `tokentempo guard` with the path of the installed program | `missing` (warning): the user has not set up the guard. That is a choice, see step 5. `other_path` (warning): the hook calls another program; change the path or run `tokentempo setup` again. `no_binary` (error): the hook is there but the program is missing or not executable; run `tokentempo setup`. `no_settings` (error): `doctor` could not read a JSON object from `settings.json`. If it is missing, run `tokentempo setup` to create it with the statusline entry. If it contains malformed JSON or has incorrect permissions, repair it before retrying setup. |
| `permission` | `permissions.allow` has an entry for `budget --json` of the program | Warning. Without it Claude Code asks on every call. Optional, see step 5 |
| `mcp` | `mcpServers.tokentempo` in the `.claude.json` that the sessions read, in the home or in the [folder of Claude Code](cli.md#claude-codes-folder) | Warning. Run `tokentempo setup --mcp` (step 3) |
| `guard` | the setting `agent_guard_enabled` is on | Warning when off. It is the user's choice; `"$TT" config agent_guard_enabled true` turns it on |
| `budget` | `budget.json` exists and is fresh (observation less than 30 minutes old) | Warning, normal after an install. Right after it the finding is `budget.json is missing.`; once a first call has produced the file without a fresh observation it reads `The last observation is older than 30 minutes, the budget counts as unknown.` Either way the numbers arrive after the first answer in a Claude Code session, or run `"$TT" collect --force` |
| `statusline` | the statusline entry calls tokentempo | Warning. Run `tokentempo setup` |
| `skill` | `~/.claude/skills/tokentempo` is a valid link | Warning. Run `tokentempo setup --skill-link` (step 3) |
| `retention` | `cleanupPeriodDays` in `~/.claude/settings.json` is at least 84 (12 weeks, what the cold start reads) | Warning when it is missing, not a whole number, or below 84: Claude Code then deletes session logs after 30 days (its default) or the given days, and the cold start sees fewer weeks. Add `"cleanupPeriodDays": 90` to `settings.json`. Logs already deleted do not come back |
| `history` | the history file is not damaged, the hourly values from the session logs are there and at most a day old, and keeping them did not fail | Warning. `damaged`: `history.sqlite3` is broken; the next run of the collector restores it from its copy. `restored`, `restarted`: that happened within the last seven days (`restarted`: without a usable copy). `no_copy`: the next run of the collector makes the copy. `missing` right after the installation means the first run of the collector is still working; wait some minutes. Otherwise run `tokentempo bootstrap` and follow the hint in the finding |
| `metering` | `metering.json`, the user's own periods, is missing or readable | Warning: none of the entries counts. The file is the user's, say so instead of changing it |
| `config` | `config.json`, the settings, is missing or usable | Warning. `damaged`, `no_object`: the defaults apply and `tokentempo config` refuses changes until the file is corrected. `invalid`: the named setting falls back to its default. `typo`: a key looks misspelled and has no effect. The file is the user's and may hold a secret, say what `doctor` says instead of reading or changing it |
| `install` | `install.json` is there, and what it names fits: the origin still exists, the fallback copy matches it, the app has the core's version | `missing` (warning): no record, an install from before `setup`; run `tokentempo setup` once. `wrapper_missing` (warning): the wrapper `bin/tokentempo` is gone or not executable, so the statusline shows nothing; rerun `tokentempo setup`. `origin_removed`, `copy_stale`, `app_outdated`, `python_missing` (warnings): follow the hint in the finding. `no_python` (error): none of the wrapper's Python candidates is executable. Install Python 3.9 or newer and rerun setup |
| `log` | a started subagent has been logged since the hook was last changed | Warning only with the hook set up: a new hook acts only in Claude Code sessions started afterwards. Restart the session and start a subagent. If you start one in an old session, it will not be logged |
| `config_dir` | the [folder of Claude Code](cli.md#claude-codes-folder) that `setup` noted can be listed, and `CLAUDE_CONFIG_DIR` of this session names the same | Warning. `unreachable`: connect the drive or allow the access. `differs` or `unrecorded`: if the folder of this session is the one that counts, run `tokentempo setup` from here; the user decides which account counts |

Any check can also end as `unreadable` (error): a file could not be read. Check the permissions of the files in `~/.claude` and, for `config`, of `config.json` in the data folder.

The target state for a finished install without step 5: exit code 0, no error. Warnings for `hook`, `permission` and, right after the install, `budget` are expected.

## 5. Optional: the guard and the permission

Do this step only if the user asks for it. The guard is a hook that asks before an expensive subagent starts when the budget is tight; it never refuses a start. The permission lets agents read the budget through `budget --json` without a prompt each time.

The hook is the switch `--guard` (`tokentempo setup --guard`, which also backs up `settings.json`; it leaves an equivalent hook alone). The permission `setup` does not write. If you add by hand, both go into `~/.claude/settings.json`. Make a backup first and tell the user where it is:

```bash
cp ~/.claude/settings.json ~/.claude/settings.json.bak-agent-install
```

Merge the following into the existing file. Do not replace the file: add the hook entry to the existing `hooks.PreToolUse` list (create the list if it does not exist) and the permission string to `permissions.allow`. Replace `/Users/<user>` with the real home folder. `doctor` expects the matcher to be exactly `Agent`, the command to call the installed program with `guard`, and the permission to contain `bin/tokentempo` and `budget --json`.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Agent",
        "hooks": [
          {
            "type": "command",
            "timeout": 3,
            "command": "B='/Users/<user>/Library/Application Support/tokentempo/bin/tokentempo'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"
          }
        ]
      }
    ]
  },
  "permissions": {
    "allow": [
      "Bash(\"/Users/<user>/Library/Application Support/tokentempo/bin/tokentempo\" budget --json)"
    ]
  }
}
```

If the program is ever missing, the hook ends with exit 0 and does nothing. Run `"$TT" doctor` afterwards: `hook` and `permission` should be `ok`, and `log` shows a warning until a subagent has been started in a new session. Tell the user that a session that is already running does not see the new hook.

## 6. First query

```bash
"$TT" budget
```

It prints the budget state for agents as JSON. Right after the install, without data from a Claude Code session, it prints `{"version": 2, "status": "unknown"}`. That is correct: with `unknown`, nothing is decided from the budget. Once Claude Code has answered a prompt, the statusline delivers the limits and the output gains the fields per window (`status` is then `ok`; all fields are in [cli.md](cli.md)). So ask the user to write one prompt in a Claude Code session, then run the command again. The statusline in that session shows the used and the expected share, for example `↗ 42 % ▸ 78 %`.

Finish with `"$TT" doctor` once more and give the user the result in your own words: what works, which warnings remain and why.

## 7. Uninstall

With Homebrew run `tokentempo teardown` first, then `brew uninstall tokentempo`. In the clone, or with `tokentempo teardown` from the installed program (add `--dry-run` to see first):

```bash
./uninstall.sh            # same as: tokentempo teardown; keeps the usage history
./uninstall.sh --purge    # same as: tokentempo teardown --purge; also deletes the history, the app and the app's own data
```

`teardown` unregisters the app's login item, removes the MCP entry, the hook, the skill link and the statusline entry (or restores the statusline that was chained) that `setup` wrote, stops the collector and removes the program files. An entry you made by hand stays (`kept (not ours)`); take it back yourself:

```bash
claude mcp remove --scope user tokentempo
rm ~/.claude/skills/tokentempo
```

Without `--purge` these stay: the data folder `~/Library/Application Support/tokentempo` with the history, `config.json`, `budget.json` and `logs/`, the app in `~/Applications`, an empty `~/.claude/skills/` if the link was its only content, and `settings.json` without the statusline entry. `--purge` deletes the data folder and the app's own data too. `rm` removes only the link, written without a trailing slash, not the folder in the clone. If step 5 was done by hand, remove the `Agent` hook entry and the permission string from `~/.claude/settings.json` by hand (or restore the backup if nothing else changed in the file since). A leftover hook does no harm: if the program is gone, it exits with 0. Delete the clone last.
