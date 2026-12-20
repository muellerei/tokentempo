# Changelog

All notable changes to tokentempo are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `tokentempo doctor` has a new check, `retention`: it warns when `cleanupPeriodDays` in `~/.claude/settings.json` is missing or below 84 days. Claude Code deletes session logs after 30 days by default, so the cold start would see only about 4 of the 12 weeks it reads. The fix names `"cleanupPeriodDays": 90` and says that logs already deleted do not come back. Reference: [docs/cli.md](docs/cli.md#doctor-checking-the-setup).
- The Mac app has a switch "This week | Last week" above the guard and costs sections. It changes both at once without asking the core again, is not stored, and is absent when the app counts the last 7 days. `tokentempo json` gives `costs_previous` and `guard_stats_previous` for the 7 days before the start of the week (`null` without a week, and `costs_previous` with `--no-costs`). `json` reads the logs once for both weeks, and last week stays in the cache until a new week begins.
- The Mac app remembers the size of its window across hiding and restarts (`window.json` in its data folder, written 500 ms after the last resize). The window starts hidden and appears once its size is set, so it no longer jumps; if the interface does not answer within 3 seconds, the app shows the window itself. Without a remembered place (as long as you have not moved it) it appears under the menu bar symbol right from the start instead of in the middle of the screen (the app sets up the symbol before the window first shows and waits up to one second for the system to give it its place, so the window opens where a later click would put it; if the symbol stays off every screen, the window goes top right). The size is limited to the usable area of the screen and stays at least 380 points wide and 360 points high (a window dragged down to a sliver would otherwise be stored and open nearly invisible), unless the screen is lower.
- The Mac app also remembers where its window is, whatever the setting "Hide the window on a click elsewhere or Esc" says; the setting only decides whether the window hides (`x` and `y` in `window.json`, written when you stop moving it). A click on the symbol shows or hides the window without moving it; without a remembered place (as long as you have not moved it) it opens under the symbol. If the screen it was on is gone, the window opens under the symbol and the remembered position comes back with the screen; a window that hangs over a screen edge or the Dock stays where you put it, as long as its top strip can still be grabbed (otherwise it is pushed back onto the screen, or opens under the symbol when less than half of it lies there).

### Changed

- In the Mac app, the costs lists per feature and per role show 5 rows and a button "Show more (N)" instead of "+N more". Opened, a list shows up to 50 rows and a last row "N more, together X" with the weighted sum of the rest; the state stays until the app is restarted. `tokentempo json` delivers up to 50 rows per list and the new fields `features_omitted_weighted` and `roles_omitted_weighted`; `costs --json` and the MCP tool `costs` are unchanged.
- The Mac app hides the Costs and Guard sections by default; two checkboxes in its settings show them. While the costs are off, the app asks for `json --no-costs` and does not calculate them (3 to 6 s on a cold cache). `tokentempo costs` and the MCP tool `costs` are unchanged.
- In the Mac app, costs and guard count from the start of the subscription week instead of over the last 7 days; the headings name the period ("since Mon 10:00"). Without a known week they keep the last 7 days. `tokentempo json` gives both sections `since`, `until` and `basis` for it (`costs` had `since` before), `version` stays 2. The CLI commands `costs` and `guard-stats` and the MCP tools are unchanged.

### Fixed

- With screens of different resolution (Retina and an external display), the Mac app placed the window under the menu bar symbol at the wrong spot or on the wrong screen: it mixed the pixels of one screen with the scale factor of another. It now places in points with the factor of the screen the symbol is on; when a pixel value would fit two screens, the position of the pointer at the click decides, and without that evidence the window goes top right.
- Ignore a reading whose reset has already passed, so an idle session can no longer overwrite the new week and skew the forecast and the guard.
- Preserve legacy statusline ownership through partial or failed setup so teardown can remove the old command.
- Allow guard setup when Claude Code's settings contain `"hooks": null`.
- Prevent a collector from restoring the Homebrew fallback copy after teardown.
- Preserve edited statusline commands and keep their wrapper available until they are ready for teardown.
- Keep the collector's files for a retry if teardown cannot unload it.
- Restore the previous Mac app if the local build script cannot install the staged bundle.

## [0.2.0] - unreleased

Installing and removing moved into the core. `install.sh` and `uninstall.sh` stay, as thin shells around two new commands.

### Added

- `tokentempo setup` installs for the current user: the copy of the core, the wrapper, the install record `install.json`, the start history, the collector (launchd) and the statusline. What it wrote into `settings.json` and the MCP configuration is recorded step by step, so an interrupted run does not lose track of it. It checks everything it copies (including the app bundle) for foreign owners and write access, not only the Python files. It prints one line per step (`ok`, `unchanged`, `skipped`, `warning`, `failed`), writes only what changed, so a second run writes nothing, keeps the first backup of `settings.json` (`settings.json.bak-tokentempo`, the state before tokentempo touched it) on later runs, and `--dry-run` shows the plan without a trace on disk. `--no-statusline` and `--core-only` behave as they did on `install.sh`. Reference: [docs/cli.md](docs/cli.md#setup-and-teardown-install-and-remove), the decision: [ADR 0023](docs/adr/0023-setup-is-a-command-of-the-core.md).
- `tokentempo teardown` takes back what `setup` installed, quits the app and unregisters its login item first, and keeps the usage history unless `--purge` is given. It removes only what `install.json` lists as written by `setup` and what is still unchanged; an equivalent entry someone else wrote (a statusline, a hook) stays and is reported as `kept (not ours)`. If the statusline, hook, MCP entry or skill link cannot be taken back, it keeps the program and the install record so that a second run tries again. `--purge` refuses a data folder that holds neither `install.json` nor the usage history. It runs from the copy, so it also works after the clone is gone.
- The switches `--guard`, `--mcp` and `--skill-link` of `setup` add the guard hook, register the MCP server (`claude mcp add --scope user`) and link the skill. They are off by default: the MCP server gives every connected agent the project paths of your projects, and `setup` says so when you switch it on. `teardown` takes each back.
- With a Homebrew origin (`<prefix>/opt/tokentempo/libexec`) the wrapper starts the core straight from there, so `brew upgrade` takes effect on the next call. After `brew uninstall` it falls back to the copy in the data folder, which `collect` keeps in step while it runs from Homebrew. `setup` also copies a built `TokenTempo.app` from the origin to `~/Applications`. The [origin](GLOSSARY.md#origin) joins the glossary.
- `tokentempo json` carries `core_version`. The app compares it with its own version and, if they differ, asks in its settings to run `tokentempo setup`; for a newer schema than it knows it shows only that hint instead of values it would misread.
- `doctor` has a check `install` (the install record): no record, a Homebrew origin that is gone, a fallback copy that differs from the origin, an app older than the core, a remembered Python that is gone (`python_missing`, the wrapper takes the next one) and a wrapper without any executable Python (`no_python`, an error). The text of `ok` names the wrapper's Python. The check `skill` counts a link to the copy in the data folder. The check `statusline` recognises the own statusline as `setup` does; a foreign command that merely contains the word `tokentempo` no longer passes.
- Every release now carries the Mac app as `TokenTempo-<version>-universal.zip` next to the source archive: built once by `release.yml` for Apple silicon and Intel, signed ad hoc with the fixed identifier, checked by `scripts/check-app-bundle.sh` before and after packing, with its SHA-256 in the release notes and a provenance attestation (`gh attestation verify`) for it and the source archive. A manual run of the workflow rehearses the build without publishing. The decision: [ADR 0024](docs/adr/0024-the-formula-ships-the-app-prebuilt.md); the steps: [docs/architecture.md](docs/architecture.md#release).
- The skill's link to the glossary is absolute, because the skill is read from a copy that holds only `src/` and `skills/`. A test keeps relative links out of the skill.
- `setup` and `teardown` leave the collector of another installation alone. The LaunchAgent has one label per user; a job loaded under it from another plist (a second data folder, another `HOME`) stays loaded and the line reads `collector: kept (not ours)` with the path of its plist. The same holds for a job that starts another program from the same plist path (another data folder under the same `HOME`). `setup --replace-collector` (also on `install.sh`) replaces it; if `launchctl print` names neither a path nor a program, the job counts as yours.

### Changed

- `install.sh` and `uninstall.sh` call `tokentempo setup` and `tokentempo teardown`; `scripts/settings_tool.py` is gone, its tests moved to the installer's. The wrapper's Python and the copy's layout changed (`app/src/cli.py`), so the first `setup` after the update replaces the copy.
- `setup` builds the start history only when `session_history.json` is missing. `install.sh` rebuilt it on every run.
- The documentation, the app's setup screen and the texts of `doctor` name `tokentempo setup` next to `./install.sh`. A test keeps every mention of `install.sh` in the README, `docs/` and the app texts paired with the command.

### Fixed

- `install.sh` and `uninstall.sh` ran the first Python they found, also one that belongs to another account (`/usr/local/bin/python3` on a Mac with several accounts) and that could be replaced by that account. The shells and the wrapper now take only a Python owned by root or by you, and `setup` takes an origin only if no one else can write it.
- An interrupted `install.sh` between removing and copying left no core, and with it a statusline and hook that called into nothing. The copy is now swapped by renaming, and the next run heals a copy that an interrupted run left half-swapped.
- A Python that is a link was judged only where it points, but the wrapper keeps the link as written; whoever may write the folder of the link could repoint it after `setup`. `setup` now judges the link and its folders too, and `install.sh` and `uninstall.sh` check the owner and the write rights of the link and its folder.
- A statusline from before `setup` was never taken over once `install.json` existed, so after `install.sh --core-only` (the app build) the next full `setup` and `teardown` left it pointing at a removed wrapper; the same after a first `setup` interrupted before the statusline step. The record now marks the statusline as open until a full run has handled it.
- `teardown` removed every equivalent guard hook once it had written one; an equivalent hook from someone else next to it now stays.
- `teardown` left the `.new-*` and `.old-*` folders of an interrupted swap (with `--purge` also beside the app). It removes them now.
- The release workflow builds with a read token and no signing token; publishing and the attestation moved to a second job that only handles the finished zip.
- The hint for a missing `claude` quotes the path of the wrapper, which holds a space in the default location.

## [0.1.0-beta.1] - 2026-12-10

First version. It runs on macOS with Python 3.9 or newer and needs no package beyond the standard library.

### Added

- The core reads the limits Claude Code passes to its statusline, keeps a history in SQLite (written only on a change) and forecasts where the weekly window will stand at its reset. It tells you in arrow and word whether there is room, you are on pace or should ease off, and it appends a warning to the statusline when the budget is tight, with the expected time of the limit.
- The forecast learns your weekly rhythm. At the first start it rebuilds a rough rhythm and the earlier weeks from your session logs. A week you measured counts more, and it counts for the hours it was measured, even if tracking began mid-week. The week end is a blend of what earlier weeks still added after this hour and how strong this week is so far. The band around it depends on the days left and tightens with the error that a daily benchmark measures on your own weeks (`tokentempo benchmark`).
- A forecast appears with the first usage of the week, with a floor under the blend so that one session cannot swing it. Measured on eight earlier weeks, the error was 65 to 72 % in hours 1 to 3 and 35 to 49 % in hours 4 to 6.
- The Mac app (Tauri 2) shows the menu bar item, the window, the Dock badge and notifications, and a settings dialog. It reads only what `tokentempo json` returns, makes no network connection, and starts only a fixed list of core calls without a shell. It registers its login item with `SMAppService` (macOS 13 or newer).
- The app and the core speak German or English. The core decides (`config language`: `auto`, `de`, `en`), so the statusline, the command line and the app always agree.
- Agent budget: `tokentempo budget --json` and `budget.json` give agents the state (factor, level, `decision_allowed`, `upgrade_allowed`, `limit_at`), `budget --reserve` and `--reserve-like` show the week factor after a planned use, and a read-only MCP server (`tokentempo mcp`) with six tools and the skill `skills/tokentempo` let an agent read it.
- The guard (`tokentempo guard`), a PreToolUse hook for the `Agent` tool. It adds a hint or asks when the budget is tight and a costly model family starts, never forbids, and lets the start through on any error. `guard-stats` counts what it did and reports `oldest_ts`, the oldest counted start in the window, because the log held only 7 days before the switch to 35.
- `tokentempo costs` reports weighted tokens per project, branch, role and model family, `costs --baseline` records the split before agent steering and `--compare-baseline` compares against it.
- `tokentempo doctor` checks the setup (hook, permission, MCP server, statusline, skill link, budget file, guard log) and only reads.
- An optional usage endpoint as a fallback source, off by default. It reads only usage numbers and starts no model request. See [SECURITY.md](SECURITY.md) and the note on terms of service.
- `GLOSSARY.md` defines each term once; the documentation links to it.
- `scripts/check.sh` runs all test suites (core under `python3` and `/usr/bin/python3`, UI with Node, shell with Cargo), and a pre-commit hook runs the parts the staged files touch.
- `tokentempo json` names `snapshot.age_shown_after`, the age in seconds from which a value is shown with its age. The statusline and the app use the same limit.
- The menu bar text carries a `~` and the tooltip names the time once the values are older than that limit.
- `tokentempo json --no-costs` skips the cost report, which takes about 5 s with a cold cache. The app uses it while its window is hidden, so the beat costs about 0.1 s, and reads the costs once whenever the window is shown.
- The heat map names its period (average week from N days of measurement, or the sum of N days of history), frames the current hour and shows weekday, hour and share of the strongest cell on hover. While it still rests on the history it names the approximate date from which your own measurement takes over, for which `json` carries `rhythm.own_days`.
- The preview in the settings dialog shows the menu bar icon in front of the title, drawn by the same code as the menu bar, so switching the icon off and on changes the preview as well.
- When the menu bar item cannot be set up, the settings offer "Try again" instead of "Allow the menu bar". macOS asks for no permission for a menu bar item, and the button only ever made a new attempt.

### Fixed

- The chart estimated the end of a week whose tracking began mid-week from session logs, scaled by the current week, and showed about 100 % for a week that had ended at 84 %. A week with a gap in tracking was dropped from the past weeks because its curve shape was unknown. Samples are stored only on a change, so the last sample is the end value of every week with a measurement, and only weeks without any sample are estimated from logs.
- A forecast could fall below current usage after a past week with an early reset, and a broken `benchmark.json` could raise an exception or put `Infinity` into the JSON. Both passed the spec check and the code review and showed up only under fuzzing. A test now generates 400 forecast cases and 15 benchmark runs from fixed seeds and checks that no number is out of range or not finite.
- For about the first 17 hours of a week the forecast stayed "early" for a fixed 10 % of its time, although earlier weeks already allowed a forecast. A first fix let the share value step in as soon as the profile share reached 3 %. The profile carries an even prior, so it gets there early: at hour 8.4 with 5 % used, a share of 3.01 % gave a forecast of 166 % and "ease", and the guard warned about a tight week. Before 10 % of the time the week now uses only the blend.
- An early window reported the factor of the straight line (1.16 in a real run) in `json`, `budget --json` and `budget_status` next to the level `early`. The factor is now `null` while the level is `early`.
- The tile "typical level" showed a different value from the one the forecast was gated on (1.8 % against 1.1 %), so the app showed "you +2 points" next to "too early". Both read one value now (`typical_level`), and the tile marks it with "~" while a week behind it was not measured at that hour.
- The note under the weekly chart named a dashed bar while the bar was not drawn. The note now follows the bar.
- `install.sh` rewrote `~/.claude/settings.json` on every run. The newer modification time made `tokentempo doctor` warn that no guard start had been logged since the last change. The file is now written only when its content changes.
- System Settings listed the collector as "python3" under "Allow in the Background", because the LaunchAgent named the interpreter and macOS shows that file name. It now runs `bin/tokentempo collect` and shows as "tokentempo".
- System Settings listed the app's autostart as "tokentempo-app" with a generic icon, because the autostart plugin wrote a LaunchAgent that points at the binary. The app registers its login item with `SMAppService` now. The bundle is signed ad hoc with the bundle identifier as its name, because before every build got a new identifier derived from its hash and the login item stayed tied to the previous build.
- Opened from the Dock or Finder, the app kept running after `uninstall.sh`, showed its last values as if they were current and could write its data back. The script now quits it. `--purge` also removes the preferences file of the app, which the final message had claimed was gone.
- The settings gear did not react to clicks in the app window. A hidden SVG that holds the hatch pattern got a box at the top of the page in the WebKit view and took every click. It no longer takes mouse events.
- The standard menu items (Hide, Quit, Undo, Cut, Copy, Paste) stayed English in the German app, because the bundle declared no localizations. The app now sends a label for each item it creates.
- The installed core stayed at its old version after `app/build.sh`, reported no language, and the app fell back to English with a switch that always showed "automatic". `install.sh --core-only` replaces only the program files, and the app says so when the core is too old.
- `costs --compare-baseline` read the session logs twice. It reads them once now.
- `window_days` of `costs --compare-baseline` is a whole number on the command line and over MCP alike.
- The statusline could fail to print a line when `limit_at` was not finite or lay more than 8 days ahead. It ignores such a value now, so it always prints a line.
- `doctor` ended in a traceback on an unreadable folder or an absurd timestamp. It prints an error line instead.
- `budget.json` kept a `limit_at` that was already in the past once a window had reached its limit. It is `null` then.
- The guard asked only before `opus` starts. It asks for every costly family now (`opus`, `fable`, unknown IDs).
- The guard logged `ok` for a week that was still early. It logs the week state now.
- The guard read role files without a limit on their kind or size, so a symlink to `/dev/zero` or a FIFO could fill or block the hook. It reads regular files only, up to 8 KiB.
- A lock timeout returned a stale budget as fresh. It no longer does.
- The MCP server exited on deeply nested JSON. It answers with a parse error now.
- Table output of `costs` and `reserve` carried control and bidi characters from foreign values such as the working directory, the branch and the role. They are replaced now, and the tables follow the language setting and use one number format.
- A test of `doctor` failed now and then because the output holds the path of a random temporary folder, and a name like `tmp_7nzm1es` contains "1e". It now looks for `e+300`, which only the number itself produces.
- When the app could not read the core (exit code, time limit, broken output), the window showed the sample data, invented numbers and curves. It now keeps the last real values with a banner that names the time and the error, or shows only the error if nothing was ever read. The menu bar item and the Dock badge are set again from those values, and the source age in the footer keeps counting.

### Changed

- The JSON contract is English (`level` and `levels` instead of the German names, `missing` and `unknown` as placeholders), weighted tokens are whole numbers, and `budget`, `guard-stats`, `json` and `reserve` are at version 2. A `budget.json` of the old version reads as unknown and is recomputed. `tokentempo pruefstand` is now `tokentempo benchmark`, and the collector writes `benchmark.json`.
- The identifiers are `io.github.muellerei.tokentempo` for the app and `io.github.muellerei.tokentempo.collector` for the LaunchAgent. The prefix rests on the GitHub account, since there is no own domain of the project.
- The default of `shared_caches` is empty. It pointed at a cache file that exists only on machines with one particular statusline script.
- The documentation is English, and the decisions are ADRs under `docs/adr/`.

### Removed

- The `/usage` fallback and its settings (`usage_probe`, `probe_min_minutes`). As of Claude Code 2.1.337, `claude -p "/usage" --output-format json` returns a list of events instead of one object, and the result text has no usage percentages anymore. The fallback had never produced a sample on the machine it was built on. Old config files still load.
- The move of a login item from the plist an earlier build wrote to `~/Library/LaunchAgents`, because no installation carries that file any more.
