# Changelog

All notable changes to tokentempo are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- [docs/privacy.md](docs/privacy.md#files-libraryapplication-supporttokentempo) and [docs/architecture.md](docs/architecture.md) now list every file tokentempo can leave in its data folder, also the locks and the short-lived files of a write, and a test keeps those lists and the calls of the Mac app in step with the code.
- For contributors: the pre-commit hook runs the core tests for every commit, also one of docs alone.
- For contributors: `scripts/ci-retry.sh` starts a run of GitHub Actions again when GitHub had no runner for it, and the release jobs after the build run on Linux.

## [0.5.0] - 2026-12-30

tokentempo now keeps, per hour, what your tokens were used for, and shows from it what one percent of the weekly limit brings. When a percent suddenly brings clearly more or fewer tokens, the app says so without guessing why. The costs section estimates how many points each project took, and `tokentempo metering add` lets you enter a change of plan yourself. The measured history now heals from a copy, and the app shows its numbers before the costs are ready.

### After updating

- With Homebrew, run `tokentempo setup` once more: it updates the Mac app. If you use `CLAUDE_CONFIG_DIR`, run it with the variable set, so that the collector and the app read the same folder as your sessions.
- Names of projects and branches are now stored on your Mac for up to 400 days. `tokentempo config collect_names off` stops that, `tokentempo collect --forget-names` removes what is stored; both are in the settings of the app too.
- The first cost report after the update reads the session logs of this week and last week again, so it takes longer.
- With `language` on `auto`, the output can change its language, because the macOS list of preferred languages now decides. `tokentempo config language en` or `de` sets it.
- A script that calls `tokentempo config` with a word it does not know, such as `disable`, now gets exit code 1.

### Added

- The Mac app names each of your own metering entries under the week bar, three at first and the rest behind "Show more", and while a detected period with less per percent runs, the section "What one percent buys" points to `tokentempo metering add`. App version 56. [docs/features.md](docs/features.md#detail-view-app-window)
- `tokentempo metering add` lets you say yourself how usage counted: with an end, like a promotion that counts instead of the announced periods; without one, as a lasting change of limit or plan that converts the earlier weeks; with `--ignore`, to switch off the report of a detected period. `tokentempo metering` lists announced periods, your entries and detected periods, `metering remove` takes an entry back, and each takes effect at once. Worth it after a switch to a smaller plan (with a quarter of the old limit 12 instead of 28 points off in that week). The entries are in `metering.json`; `doctor` has a new check `metering`. In `json`, `budget --json` and `budget_status`, `metering.periods[]` can have `source` `own`, and `metering.changes[]` is new. [docs/forecast.md](docs/forecast.md#own-entries), [docs/cli.md](docs/cli.md#metering-own-entries)
- `tokentempo collect` now keeps, per hour and for 400 days, what the tokens of the Claude Code session logs were used for: folder, project, branch, model, main session or subagent, effort, speed, agent role, skill, MCP server and entry point, with the raw token sums and the number of responses. Claude Code deletes its logs after 30 days by default, so what is not kept is lost for every later evaluation. Names of projects and branches are therefore stored far longer than before; message text, prompts, tool input and session IDs never are. `history.sqlite3` is now readable by your user only (`0600`). [docs/privacy.md](docs/privacy.md#usage-per-hour)
- tokentempo searches the usage per hour for periods in which one percent of the week limit brought clearly more or fewer tokens than usual, after every collection and without saying why. Once such a period has ended and a percent brought more in it, the forecast, `accuracy` and the benchmark convert it like an announced period, so its quiet-looking weeks no longer lower the forecast; a running one and one that brought less are never converted. Where an announced period covers the same hours, the list counts, and edges of less than 24 hours beyond it are left out. `metering.periods[]` in `json`, `budget --json` and `budget_status` has the new field `source` (`announced` or `detected`). Such finished periods are kept for 70 days and stored in `session_history.json`. `tokentempo config detected_periods off` switches the search and the conversion off, at once, and `json` has the field `detected_periods`. [docs/forecast.md](docs/forecast.md#detected-periods), [ADR 0030](docs/adr/0030-detected-periods-are-converted-only-after-they-ended.md)
- `json` says how many million tokens one percent of the week limit brought: now, usually, per week and over time (`week.tokens_per_point`). `json`, `budget --json` and `budget_status` name a detected period in `week.percent_change`. [docs/cli.md](docs/cli.md#tokens-per-point)
- The Mac app shows what one percent of the week limit brought: a new section below the earlier weeks, closed until you open it, with one bar per week and the course over 48 hours each, from the first value on. While a detected period runs, a badge next to the stage and a sentence under the week bar say so, without naming a cause. The settings have two new switches, for the detection and for storing names, and while the storing is off and names are stored, a button that removes them after asking. App version 57. [docs/features.md](docs/features.md#detail-view-app-window)
- `json` estimates how many points of the weekly limit each project took: `costs.projects` and `costs_previous.projects` share the measured points of the week out by the tokens in the usage per hour, cut at detected and converted periods, and mark every figure as an estimate. `costs --json` and the MCP server do not carry them. [docs/cli.md](docs/cli.md#field-costs-in-json)
- The costs section of the Mac app lists the projects with their weighted tokens and estimated points ("~12"), for this week and last week, above the list per branch. App version 51. [docs/features.md](docs/features.md#detail-view-app-window)
- The names in the usage per hour can be switched off and removed: `tokentempo config collect_names off` keeps folder, project, branch, agent role, skill and MCP server out of everything written from then on, `tokentempo collect --forget-names` removes the stored ones and the cached cost reports and keeps the numbers. While names are collected, `setup` says so in one line. `json` has the fields `collect_names` and `names_stored` (`true` as long as a file of the history may still hold names, also after a removal that did not finish), and `doctor` has a new check `history` that warns when keeping the usage per hour failed, or when the hourly values from the logs are missing or more than a day old. [docs/privacy.md](docs/privacy.md#usage-per-hour)

### Changed

- The hourly values the forecast reads from the session logs (`session_history.json`) are now written after every collection from the usage per hour, also after five weeks of own measurement; before, they were read from the logs at most once a day and no longer after those five weeks. So `k` and the weeks known from the logs keep moving, and forecasts change. Hours from before all logs were still there keep the higher value of the earlier file and the stored usage, and deleted logs shrink no hour. `setup` reads no logs any more: the first run of the collector does that in the background, and `tokentempo bootstrap` does it on demand. It now prints `collected`, `cached`, `no-session-logs`, `busy` or `failed` (exit code 1). [docs/forecast.md](docs/forecast.md#cold-start-from-the-session-logs)
- With `language` on `auto`, tokentempo now takes the first language of the macOS list of preferred languages that it speaks, German or English, as macOS does for its menus. Before, only the region setting counted, so French before German gave English. If your list has German and English in another order than the region says, or a third language first, you may now get the other language; `tokentempo config language de` or `en` sets one regardless of the system.

### Fixed

- The "Refresh" button of the Mac app stays locked until the new numbers are there. Before, a redraw in between could free it, and another click started a second collection beside the first. App version 61.
- The model mix in the Mac app ordered its columns by a sum the table does not show, so the order looked random and changed with the numbers. It is now fixed: fable, opus, sonnet, haiku, then any other names, with other and unknown last. App version 60. [docs/features.md](docs/features.md#detail-view-app-window)
- In the Mac app, a change of language or "Refresh" could show values read before it, until the next refresh, and switching the guard or costs section took away the message about values that could not be read, or drew old values over the hint about a newer core. App version 59.
- The Mac app showed no current numbers when calculating the costs took longer than 30 s, which happens on a loaded machine without a valid cost cache. It now reads the numbers first and shows them at once, then the costs on their own with a limit of 100 s. The costs section says when they are being read for the first time and when reading them failed, and so does the settings dialog right under "Show costs", at once when you switch it on. App version 60. [docs/features.md](docs/features.md#detail-view-app-window)
- `tokentempo config` no longer takes any word. A switch counted everything but `1`, `true`, `on` and `yes` as off, so `config agent_guard_enabled onn` switched the guard off and ended with exit code 0, and `config bar_mode quiet` was saved without effect. A switch now takes `on`/`off`, `true`/`false`, `yes`/`no` or `1`/`0`, in any case, every other setting what `config.json` accepts, and anything else ends with exit code 1, says what is expected and changes nothing. A script that switched off with another word, such as `disable`, now gets an error. [docs/settings.md](docs/settings.md#in-the-core-tokentempo-config-key-value)
- With `language` on `auto`, the language of the system is now read straight from the macOS preference file; `defaults` is only asked if that fails. Before, a busy machine could let `defaults` run into its 2 second limit, which delayed the statusline and `json` and switched the output to the language of `LANG`, or to English in the app and the collector.
- A `config.json` that cannot be read (one comma too many is enough) is no longer overwritten with the defaults by the next change of a setting, also a click in the app: `tokentempo config` now changes only the named key and refuses an unusable file with exit code 1, so unknown keys and other values stay. `setup` no longer fills an empty file when it chains a statusline. `doctor` has a new check `config` for a damaged file, dropped values and misspelled keys. In the Mac app, the switch for the unofficial usage endpoint now shows why a change failed, like the other switches. App version 58. [docs/settings.md](docs/settings.md#in-the-core-tokentempo-config-key-value)
- The measured percentages survive a broken `history.sqlite3`: after each collection it is copied to `history-copy.sqlite3`, and `collect` and `bootstrap` restore it when it is damaged, missing or empty; the broken file, or a damaged copy beside a lost history, stays as `history-damaged.sqlite3`. While a restore is still due, nothing is collected over the copy and `collect --forget-names` removes nothing. `doctor` has the codes `restored`, `restarted` and `no_copy`. `collect --forget-names` cleans the copy too and deletes the broken file, unless the history started anew without a copy and that file alone holds the earlier percentages. Deleting the history by hand now means deleting the copy as well. [docs/cli.md](docs/cli.md#restoring-the-history), [ADR 0032](docs/adr/0032-the-history-heals-from-an-hourly-copy.md)
- A damaged or locked `history.sqlite3` no longer leaves the statusline and `json` empty with exit code 1: the forecast then uses the hourly values from the session logs, a line on stderr says so, and both wait at most 1 second for a lock. `doctor` reports a damaged file (`history`, code `damaged`). [docs/cli.md](docs/cli.md)
- With `CLAUDE_CONFIG_DIR` set, `setup --mcp` and `doctor` no longer take an entry in `~/.claude.json` for the one your sessions use: Claude Code then reads only the `.claude.json` in that folder. `setup --mcp` registers the server there, `doctor` reports it as missing until then, and `teardown` removes the entry from both files; before, it failed when the entry was only in the home. [docs/cli.md](docs/cli.md#claude-codes-folder)
- With `CLAUDE_CONFIG_DIR` set, the collector and the app now find the session logs, and what is read no longer depends on who starts tokentempo: `setup` notes the folder in `install.json`, and it goes before the variable of the caller, so `costs` in a terminal with another value shows the folder of `setup` too. A log folder that was not read before has all logs read once, which also happens on the first run after the update. While the noted folder cannot be listed, nothing is read, and the new `doctor` check `config_dir` says so. The cached costs of the app now count only for the log folders they were read from, so the sums of another folder, or a previous week read while a folder was away or could not be listed, no longer stay; they are computed once more after the update. Run `tokentempo setup` with the variable set after updating, and after changing it. [docs/cli.md](docs/cli.md#claude-codes-folder), [ADR 0031](docs/adr/0031-claude-codes-folder-comes-from-setup-not-from-the-caller.md)
- A line in a session log with `Infinity` as a token count or time no longer aborts the cost report and the cold start; that response is left out.

## [0.4.0] - 2026-12-29

### Added

- tokentempo knows announced usage periods, the first one Anthropic's holiday promotion at half rate from 2026-12-21 to 2027-01-04. Earlier weeks are converted hour by hour to the rate of the running week, including the known rate of its remaining hours, so the forecast holds during a period and after it. Past weeks are still shown as Claude reported them. `accuracy`, the benchmark, `jump_share` and the rhythm from measurements are computed at the normal rate, so a period does not move them; `jump_share.total` is now `null` where there is nothing to count. Levels, `accuracy` and the guard can change because of this, which is intended. `json`, `budget --json` and `budget_status` report `metering` for the week: the tariff now, the periods that touch the running week with their phase (`upcoming`, `running`, `ended`) and how many past weeks were converted. `week.pace_ratio` in `json` is the pace of the last 24 hours against the week's average at the normal rate. The Mac app does not name a period, because it shows what the measurements show; it notes under the earlier weeks how many were converted, and its pace tile uses `pace_ratio`, so it no longer reads "faster" after a period ends (app version 49). If a period does not apply to your account, `tokentempo config announced_periods off` switches all of them off, at once everywhere; `on` brings them back. `benchmark.json` names the periods it was computed with, counts only for them and is computed again the same day after a change. [ADR 0029](docs/adr/0029-past-weeks-are-converted-by-a-shipped-list-of-periods.md)

### Fixed

- A very deeply nested line in a session log no longer makes `costs` and `json` fail; it is skipped like any other invalid line.
- The forecast was too low for people who often reach their limit. A week that stopped at 100 % entered the computation as a week that needed nothing after that hour. Such a week is now continued from the hour it stopped, like a forecast made then. Without a week at the limit the forecast is unchanged. `typical_now` can exceed 100 and is marked as estimated after the stop, and `k` no longer counts activity after it. `accuracy` now counts a forecast above 100 % as a hit for a week that ended there and skips weeks already at 100 % at mid-week. The benchmark file is computed once again (`bench_version` 2), until then the built-in error table applies. [ADR 0028](docs/adr/0028-weeks-at-the-limit-count-with-their-demand.md)

## [0.3.3] - 2026-12-27

### Changed

- The Mac app sends its notifications through Apple's current interface, `UserNotifications`. At start it asks macOS for the permission, so after the update macOS may ask once. Banners also appear while the app is in front, a click on one brings back a hidden window, and the settings say when macOS reports no permission. The Dock badge needs the same permission. App version 48. [ADR 0027](docs/adr/0027-notifications-go-straight-to-usernotifications.md)

### Fixed

- The developer console of the Mac app no longer reports `notification.is_permission_granted not allowed`.

## [0.3.2] - 2026-12-27

### Added

- A case study of the forecast on nine real weeks: how far it was from the week end on each day after the reset, compared with a straight-line estimate, from which day it can be relied on, and where it misses. Linked from the README. [docs/accuracy.md](docs/accuracy.md)
- The MCP tool `costs` takes `days` like `tokentempo costs --days`, fractions included, so an agent can ask how many tokens went in the last six hours (`days: 0.25`). Before, a `days` sent along was ignored without an error and the answer covered 14 days. It also means an agent can now see project paths and branch names further back than 14 days, up to 3650. [docs/mcp.md](docs/mcp.md)

### Changed

- The sentence under the week bar no longer calls the upper edge of the band the worst case. It now reads "Likely 80 % at the reset, about 95 % if the week runs high" (German: "bei stärkerem Verlauf etwa 95 %"). The upper edge is the forecast plus its mean error, and replayed on the measured weeks the week ended above it in about three of ten forecasts, so "worst case" promised a bound the band does not give. Only the wording changes, the band is the same. App version 47. [docs/forecast.md](docs/forecast.md#sentence-under-the-bar)

## [0.3.1] - 2026-12-21

### Added

- The tile "Usual at this time" in the Mac app now says over how many weeks its value is the mean, for example "mean of 8 weeks" above "you: ▲ +18 points". Weeks known only from the Claude Code session logs count too, so in the first weeks the value can sit far from your recent measured weeks, and the tile did not say why. The JSON of `tokentempo json` carries the number as `week.typical_weeks` (`null` without a typical level); the forecast itself is unchanged. App version 46. [docs/cli.md](docs/cli.md)

### Changed

- When `tokentempo setup --mcp` finds an MCP entry named `tokentempo` that is not this installation's, it now also prints what that entry runs and the two commands that switch to this installation, instead of only `mcp: kept (not ours)`.

### Fixed

- `tokentempo doctor` now warns when the wrapper `bin/tokentempo` in the data folder is missing or not executable. Before, the statusline stayed empty while `doctor` reported everything in order.
- `tokentempo teardown` without `--purge` no longer claims to keep an app or a data folder that is not there. Without `~/Applications/TokenTempo.app` the line now reads `app: skipped (no app installed)`, without a data folder `data: skipped (no data folder)`; before, both said `kept <path>, --purge removes it`, for example on a fresh machine without the app.

## [0.3.0] - 2026-12-20

### Added

- `brew install muellerei/tap/tokentempo` installs tokentempo, and `tokentempo setup` does the rest. The formula has carried the core since shortly after `0.2.0`; from `0.3.0` it also brings the ready-built Mac app (no Rust needed), which `setup` copies to `~/Applications/TokenTempo.app`. Run `setup` again after `brew upgrade` to update it. The app is signed ad hoc and not notarized; a file Homebrew downloads carries no quarantine mark, so macOS does not check it. [docs/installation.md](docs/installation.md#with-homebrew), [ADR 0024](docs/adr/0024-the-formula-ships-the-app-prebuilt.md)

### Changed

- From `0.3.0` the release publishes the built Mac app as `TokenTempo-<version>-universal.zip` next to the source archive, with its SHA-256 in the release notes and a provenance attestation for both files. The zip goes from the build job to the publishing job as an artifact, and `actions/download-artifact` stops the release when the digest differs from the one measured at upload (`digest-mismatch: error`). A manual run of the workflow now hands the zip on and downloads it again in a second job with a read token, and publishes and attests nothing. [ADR 0026](docs/adr/0026-licence-notices-come-from-cargo-about.md), [docs/architecture.md](docs/architecture.md#release)
- The release builds the app with a file of licence notices inside (`Contents/Resources/LICENSES.txt`): the own licence first, then the licence text and the project of every Rust crate in the app, made from `Cargo.lock` on every build with `cargo-about` and checked by `scripts/check-licence-notices.py` and `scripts/check-app-bundle.sh`. A crate whose licence is not on the list, whose text cannot be found in its own source, or that is under MPL-2.0 without a source line stops the release. [ADR 0026](docs/adr/0026-licence-notices-come-from-cargo-about.md)
- The app no longer contains the test files of its interface: they moved from `app/ui` to `app/ui-tests`, so the app bundle holds only `index.html` and the scripts it loads.

## [0.2.0] - 2026-12-20

Installing and removing moved into the core. `install.sh` and `uninstall.sh` stay, as thin shells around two new commands. The Mac app can show the costs and the guard of the subscription week, and it remembers where you put its window.

### Added

- `tokentempo setup` installs the core, the collector and the statusline for the current user. It prints one line per step, writes only what changed, keeps the first backup of `settings.json` (`settings.json.bak-tokentempo`), and `--dry-run` shows the plan without writing anything. [docs/cli.md](docs/cli.md#setup-and-teardown-install-and-remove), decision: [ADR 0023](docs/adr/0023-setup-is-a-command-of-the-core.md)
- `tokentempo teardown` takes back what `setup` installed and is still unchanged. An equal entry someone else wrote stays and is reported as `kept (not ours)`. The usage history stays unless you add `--purge`. It runs from the installed copy, so it also works after the clone is gone.
- `setup --guard --mcp --skill-link` adds the guard hook, the MCP server and the skill link. They are off by default, because the MCP server gives every connected agent the paths of your projects. `teardown` takes each back.
- Installed with Homebrew, the wrapper runs the core from the Homebrew folder ([origin](GLOSSARY.md#origin)), so `brew upgrade` takes effect on the next call. After `brew uninstall` it falls back to the copy in the data folder. `setup` also copies a built `TokenTempo.app` to `~/Applications`.
- The Mac app compares its version with the core's (`core_version` in `tokentempo json`) and asks you to run `tokentempo setup` when they differ. For a newer schema than it knows it shows only that hint, not values it would misread.
- `doctor` checks the installation (`install`): a missing install record, a Homebrew origin that is gone, a fallback copy that differs from the origin, an app older than the core, and a missing Python. The check `statusline` no longer passes a foreign command that merely contains the word `tokentempo`.
- Every release carries its own source archive `tokentempo-<version>.tar.gz`, with its SHA-256 and a provenance attestation. The release also builds the Mac app for Apple silicon and Intel and checks it, but does not publish it yet: you build the app with `app/build.sh`. Decision: [ADR 0025](docs/adr/0025-the-first-releases-ship-the-source-only.md); steps: [docs/architecture.md](docs/architecture.md#release).
- The skill links to the glossary with an absolute URL, because it is read from a copy that holds only `src/` and `skills/`.
- `setup` and `teardown` leave the collector of another installation alone and report `collector: kept (not ours)`. `setup --replace-collector` replaces it.
- `tokentempo doctor` warns when Claude Code keeps its session logs for less than 84 days (`cleanupPeriodDays` in `~/.claude/settings.json`). Claude Code deletes them after 30 days by default, so the cold start sees only about 4 of the 12 weeks it reads. The warning names `"cleanupPeriodDays": 90`; logs already deleted do not come back. [docs/cli.md](docs/cli.md#doctor-checking-the-setup)
- The Mac app switches costs and guard between "This week" and "Last week". `tokentempo json` gives `costs_previous` and `guard_stats_previous` for it.
- The Mac app remembers the size and position of its window across hiding and restarts. Until you move it, it opens under the menu bar symbol. [docs/features.md](docs/features.md#window-and-refresh)
- The skill ends with an example policy for acting on the budget: which model and how many agents per week level, and when to check `reserve` first. Rules of your own take precedence. [skills/tokentempo/SKILL.md](skills/tokentempo/SKILL.md#example-policy)

### Changed

- `install.sh` and `uninstall.sh` call `tokentempo setup` and `tokentempo teardown`. The first `setup` after the update replaces the installed copy, because its layout changed.
- `setup` builds the start history only when `session_history.json` is missing. `install.sh` rebuilt it on every run.
- The documentation, the app's setup screen and `doctor` name `tokentempo setup` next to `./install.sh`.
- The Mac app hides the Costs and Guard sections until you switch them on in its settings, and does not calculate the costs while they are off (3 to 6 s on a cold cache).
- In the Mac app, costs and guard count from the start of the subscription week instead of the last 7 days, and the headings name the period. `tokentempo json` gives both sections `since`, `until` and `basis`; `version` stays 2. The CLI commands and the MCP tools are unchanged.
- In the Mac app, the costs per feature and per role show 5 rows and "Show more (N)", opened up to 50 rows with the rest summed in a last row. `tokentempo json` delivers up to 50 rows per list and the new fields `features_omitted_weighted` and `roles_omitted_weighted`.

### Fixed

- `install.sh` and `uninstall.sh` ran the first Python they found, also one owned by another account (`/usr/local/bin/python3` on a Mac with several accounts), which that account could replace. They and the wrapper now take only a Python owned by root or by you, and `setup` takes an origin only if no one else can write it.
- An `install.sh` interrupted between removing and copying left no core, and a statusline and hook that called into nothing. The copy is now swapped by renaming, and the next run repairs a half-swapped copy.
- A Python reached through a link was checked only at its target, but whoever may write the link's folder could repoint it after `setup`. `setup`, `install.sh` and `uninstall.sh` now check the link and its folders too.
- After `install.sh --core-only` (the app build) or a `setup` interrupted before the statusline step, a later full `setup` never took over an older statusline, and `teardown` left it pointing at a removed wrapper. The install record now marks the statusline as open until a full run has handled it.
- `teardown` removed every equivalent guard hook once it had written one. An equivalent hook from someone else now stays.
- `teardown` left the `.new-*` and `.old-*` folders of an interrupted swap behind. It removes them now.
- The release workflow builds with a read token and no signing token; publishing and the attestation run in a second job that builds nothing.
- The hint for a missing `claude` quotes the path of the wrapper, which holds a space in the default location.
- With a Retina and an external screen, the Mac app placed its window at the wrong spot or on the wrong screen: it mixed the pixels of one screen with the scale factor of another. It now places the window in points of the screen the symbol is on.
- A reading whose reset had already passed, for example from an idle session, could overwrite the new week and skew the forecast and the guard. Such readings are ignored now.
- `teardown` removes the statusline command of an older installation also after a partial or failed `setup`.
- `setup --guard` failed when `settings.json` contained `"hooks": null`.
- A collector could put the Homebrew fallback copy back after `teardown`.
- A statusline command you edited is kept, and its wrapper stays until `teardown` can take the command back.
- If `teardown` cannot unload the collector, it keeps the collector's files so that a second run can retry.
- `app/build.sh` restores the previous app when it cannot install the new one.

## [0.1.0-beta.1] - 2026-12-10

First version. It was not published and ran only on the machine it was built on; 0.2.0 is the first public release. It runs on macOS with Python 3.9 or newer and needs no package beyond the standard library.

### Added

- The core reads the limits Claude Code passes to its statusline, keeps a history in SQLite and forecasts where the weekly window will stand at its reset. An arrow and a word say whether there is room, you are on pace or should ease off, and the statusline adds a warning with the expected time of the limit when the budget is tight.
- The forecast learns your weekly rhythm. At the first start it rebuilds a rough rhythm and the earlier weeks from your session logs; weeks you measured count more. The week end is a blend of what earlier weeks still added after this hour and how strong this week is so far, inside a band that narrows toward the reset and with the error `tokentempo benchmark` measures on your own weeks. [docs/forecast.md](docs/forecast.md)
- A forecast appears with the first usage of the week, with a floor under the blend so that one session cannot swing it. Measured on eight earlier weeks, the error was 65 to 72 % in hours 1 to 3 and 35 to 49 % in hours 4 to 6.
- The Mac app (Tauri 2) shows the menu bar item, the window, the Dock badge, notifications and a settings dialog. It reads only what `tokentempo json` returns, makes no network connection, and starts only a fixed list of core calls without a shell. It registers its login item with `SMAppService` (macOS 13 or newer).
- The app and the core speak German or English. The core decides (`config language`: `auto`, `de`, `en`), so the statusline, the command line and the app always agree.
- Agents read the budget through `tokentempo budget --json`, `budget.json`, a read-only MCP server (`tokentempo mcp`, six tools) and the skill `skills/tokentempo`. `budget --reserve` and `--reserve-like` show the week factor after a planned use. [docs/cli.md](docs/cli.md#budget---json-contract-for-agents)
- The guard (`tokentempo guard`), a PreToolUse hook for the `Agent` tool, adds a hint or asks when the budget is tight and a costly model family starts. It never forbids and lets the start through on any error. `guard-stats` counts what it did.
- `tokentempo costs` reports weighted tokens per project, branch, role and model family. `costs --baseline` records the split before agent steering, `--compare-baseline` compares against it.
- `tokentempo doctor` checks the setup (hook, permission, MCP server, statusline, skill link, budget file, guard log) and only reads.
- An optional usage endpoint as a fallback source, off by default. It reads only usage numbers and starts no model request. See [SECURITY.md](SECURITY.md) and the note on terms of service.
- `GLOSSARY.md` defines each term once; the documentation links to it.
- `scripts/check.sh` runs all test suites (core under `python3` and `/usr/bin/python3`, UI with Node, shell with Cargo), and a pre-commit hook runs the parts the staged files touch.
- Values older than a limit the core names (`snapshot.age_shown_after` in `json`) show their age: the menu bar text carries a `~`, and the tooltip names the time. The statusline uses the same limit.
- `tokentempo json --no-costs` skips the cost report, which takes about 5 s with a cold cache. The app uses it while its window is hidden, so a refresh costs about 0.1 s.
- The heat map names its period, frames the current hour and shows the strongest cell on hover. While it still rests on the session logs, it names roughly when your own measurement takes over (`rhythm.own_days` in `json`).
- The preview in the settings dialog draws the menu bar icon with the same code as the menu bar, so switching the icon off and on changes the preview as well.
- When the menu bar item cannot be set up, the settings offer "Try again" instead of "Allow the menu bar". macOS asks for no permission for a menu bar item, and the button only ever made a new attempt.

### Fixed

- The chart showed about 100 % for a week that had ended at 84 %, because it estimated weeks whose tracking began mid-week from the session logs, and a week with a gap in tracking was dropped from the past weeks. Samples are stored only on a change, so the last sample is the end value of every measured week; only weeks without any sample are estimated now.
- A forecast could fall below current usage after a past week with an early reset, and a broken `benchmark.json` could raise an exception or put `Infinity` into the JSON. Both passed the spec check and the code review and showed up only under fuzzing. A test now generates 400 forecast cases and 15 benchmark runs from fixed seeds and checks every number.
- For about the first 17 hours of a week the forecast stayed "early", although earlier weeks already allowed one. A first fix let the share step in at 3 %, which the even prior reaches early: at hour 8.4 with 5 % used it forecast 166 %, and the guard warned about a tight week. Before 10 % of the week the forecast now uses only the blend.
- An early window reported the factor of the straight line (1.16 in a real run) next to the level `early`. The factor is now `null` while the level is `early`.
- The tile "typical level" showed a different value from the one the forecast was gated on (1.8 % against 1.1 %), so the app showed "you +2 points" next to "too early". Both read one value now.
- The note under the weekly chart named a dashed bar that was not drawn. The note now follows the bar.
- `install.sh` rewrote `~/.claude/settings.json` on every run, and the newer modification time made `doctor` warn that no guard start had been logged since. The file is now written only when its content changes.
- System Settings listed the collector as "python3" under "Allow in the Background", because the LaunchAgent named the interpreter. It now runs `bin/tokentempo collect` and shows as "tokentempo".
- System Settings listed the app's autostart as "tokentempo-app" with a generic icon, because the autostart plugin wrote a LaunchAgent that points at the binary. The app registers its login item with `SMAppService` now and is signed ad hoc with a fixed identifier; before, every build got a new identifier, and the login item stayed tied to the previous build.
- Opened from the Dock or Finder, the app kept running after `uninstall.sh`, showed its last values as current and could write its data back. The script now quits it, and `--purge` also removes the app's preferences file, which the final message had claimed was gone.
- The settings gear did not react to clicks: a hidden SVG with the hatch pattern took every click in the WebKit view. It no longer takes mouse events.
- The standard menu items (Hide, Quit, Undo, Cut, Copy, Paste) stayed English in the German app, because the bundle declared no localizations. The app now labels each item it creates.
- After `app/build.sh` the installed core stayed at its old version, and the app fell back to English. `install.sh --core-only` replaces only the program files, and the app says so when the core is too old.
- `costs --compare-baseline` read the session logs twice. It reads them once now.
- `window_days` of `costs --compare-baseline` is a whole number on the command line and over MCP alike.
- The statusline could print no line when `limit_at` was not finite or lay more than 8 days ahead. It ignores such a value now.
- `doctor` ended in a traceback on an unreadable folder or an absurd timestamp. It prints an error line instead.
- `budget.json` kept a `limit_at` that was already in the past once a window had reached its limit. It is `null` then.
- The guard asked only before `opus` starts. It asks for every costly family now (`opus`, `fable`, unknown IDs).
- The guard logged `ok` for a week that was still early. It logs the week state now.
- The guard read role files of any kind and size, so a symlink to `/dev/zero` or a FIFO could fill or block the hook. It reads regular files only, up to 8 KiB.
- A lock timeout returned a stale budget as fresh. It no longer does.
- The MCP server exited on deeply nested JSON. It answers with a parse error now.
- Table output of `costs` and `reserve` carried control and bidi characters from foreign values such as the working directory, the branch and the role. They are replaced now, and the tables follow the language setting and use one number format.
- A test of `doctor` failed now and then, because a random temporary folder like `tmp_7nzm1es` contains "1e". It now looks for `e+300`, which only the number itself produces.
- When the app could not read the core, the window showed the sample data with invented numbers. It now keeps the last real values with a banner that names the time and the error, or shows only the error if nothing was ever read.

### Changed

- The JSON contract is English (`level` and `levels` instead of the German names, `missing` and `unknown` as placeholders), weighted tokens are whole numbers, and `budget`, `guard-stats`, `json` and `reserve` are at version 2. A `budget.json` of the old version reads as unknown and is recomputed. `tokentempo pruefstand` is now `tokentempo benchmark`, and the collector writes `benchmark.json`.
- The identifiers are `io.github.muellerei.tokentempo` for the app and `io.github.muellerei.tokentempo.collector` for the LaunchAgent, based on the GitHub account because the project has no domain of its own.
- The default of `shared_caches` is empty. It pointed at a cache file that exists only on machines with one particular statusline script.
- The documentation is English, and the decisions are ADRs under `docs/adr/`.

### Removed

- The `/usage` fallback and its settings (`usage_probe`, `probe_min_minutes`). As of Claude Code 2.1.337, `claude -p "/usage" --output-format json` returns a list of events instead of one object, and the result text has no usage percentages anymore. The fallback had never produced a sample on the machine it was built on. Old config files still load.
- The move of a login item from the plist an earlier build wrote to `~/Library/LaunchAgents`, because no installation carries that file any more.
