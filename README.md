<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/banner-dark.svg">
    <img src="docs/images/banner-light.svg" width="900" alt="tokentempo: shows how much of your Claude limit is used, forecasts where the week lands at the reset, and tells agents when the budget is tight">
  </picture>
</p>

<p align="center">
  <b>Am I using my Claude limit too fast, or too slowly?</b><br>
  tokentempo compares what you have used with the time that has passed, forecasts where the week lands at the reset, and lets your agents read the result.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/muellerei/tokentempo?style=flat-square" alt="MIT license"></a>
  <a href="#install"><img src="https://img.shields.io/badge/macOS-13%2B-blue?style=flat-square" alt="macOS 13+"></a>
  <a href="#limits"><img src="https://img.shields.io/badge/Python-3.9%2B-blue?style=flat-square" alt="Python 3.9+"></a>
</p>

<p align="center">
  <a href="#install">Install</a> · <a href="#why">Why</a> · <a href="#what-it-does">What it does</a> · <a href="#agents">Agents</a> · <a href="#what-it-can-reach">What it can reach</a> · <a href="#how-it-differs">How it differs</a> · <a href="#limits">Limits</a> · <a href="#tested-on">Tested on</a> · <a href="CHANGELOG.md">Changelog</a> · <a href="CONTRIBUTING.md">Contributing</a>
</p>

Claude Code shows your subscription limit as a percentage, but a percentage alone does not say whether it will last. 42 % on Monday is fine; 42 % on Tuesday morning is not. tokentempo puts the used share next to the share of the week that has passed, in the macOS menu bar and in the Claude Code statusline, and forecasts where you will land at the next reset. It learns your weekly rhythm, so nights and weekends do not count as working time. Agents can read the same numbers through a command or an MCP server, and a [guard](GLOSSARY.md#guard) asks before an expensive subagent starts when the budget is tight.

```text
↗ 42 % ▸ 78 %
```

*42 % of the weekly limit used, about 78 % expected at the reset, room to spare.*

![The weekly limit from Wednesday to Wednesday: usage so far, the plan that would land exactly on 100 %, the forecast to the reset inside a band that widens toward the end](docs/images/week.svg)

*Drawn, not recorded: an illustration of one week.*

> **Beta:** `0.4.0`, tried on one Mac so far. Reports are welcome, and a short "works on my Mac" helps most: [CONTRIBUTING.md](CONTRIBUTING.md).

> **Not affiliated with Anthropic.** Claude is a trademark of Anthropic. tokentempo is an independent tool.

## Install

Needs macOS 13 or newer, Python 3.9 or newer and [Claude Code](https://code.claude.com) signed in with a Claude subscription. Tell your agent:

> Install tokentempo following https://github.com/muellerei/tokentempo/blob/main/docs/agent-install.md and run `tokentempo doctor`.

[The guide](docs/agent-install.md) checks what is already there, installs, and checks the result. `doctor` exits 0 when everything is ready.

With Homebrew (the core: statusline and collector, the guard and the MCP server by switch as below, and the Mac app, ready built):

```bash
brew install muellerei/tap/tokentempo
tokentempo setup            # one line per step, writes only what changed; --dry-run shows the plan first
```

Homebrew keeps the program in its own folder. The statusline and the collector run a small wrapper in the data folder that starts the core from there, so `brew upgrade tokentempo` takes effect on the next call. Before `brew uninstall tokentempo`, run `tokentempo teardown`.

The formula brings the Mac app ready built (universal, for Apple silicon and Intel), so Rust is not needed. `tokentempo setup` copies it to `~/Applications/TokenTempo.app`; run `tokentempo setup` again after `brew upgrade tokentempo` to update that copy. The app is signed ad hoc and not notarized, and a file that Homebrew downloads carries no quarantine mark, so macOS does not check the app when it starts: whoever trusts the formula trusts the app. The zip `TokenTempo-<version>-universal.zip` under Releases is the file the formula downloads. It is there so you can check where the app comes from (`gh attestation verify`, see [docs/architecture.md](docs/architecture.md#release)); the app alone does not work without the core.

By hand, in a clone:

```bash
git clone https://github.com/muellerei/tokentempo.git && cd tokentempo
./install.sh --dry-run      # tokentempo setup --dry-run: shows the plan, writes nothing
./install.sh                # runs tokentempo setup: core, collector, statusline entry
app/build.sh                # optional: builds the Mac app, installs ~/Applications/TokenTempo.app
```

`install.sh` runs `tokentempo setup` from the clone; once installed you can run `tokentempo setup` yourself (it prints one line per step and writes only what changed). The app is built from the clone with `app/build.sh`, which needs Rust and `cargo install tauri-cli`; with Homebrew you do not build it. `setup` backs up `~/.claude/settings.json` first and chains a statusline you already have. It registers neither the guard, the MCP server nor the skill link unless you ask with a switch, once:

```bash
./install.sh --guard --mcp --skill-link     # tokentempo setup --guard --mcp --skill-link
```

`--mcp` is a switch of its own because the server gives every connected agent the project paths of your projects ([privacy](docs/privacy.md)). The skill needs `--skill-link` (or `npx skills add muellerei/tokentempo`): Claude Code does not take skills from an MCP server yet.

Installed from a clone, the program is not on your `PATH`: it lives at `~/Library/Application Support/tokentempo/bin/tokentempo`. This README writes `tokentempo` for short; run it by that path, or add `alias tokentempo="$HOME/Library/Application Support/tokentempo/bin/tokentempo"` to your shell profile.

Details, options and troubleshooting: [docs/installation.md](docs/installation.md).

## Why

A limit that resets every week is a pace problem, and a number without a pace is hard to read. I found two things missing in the tools I looked at (compared [below](#how-it-differs)): a forecast that follows how you work, and a way for the agents you start to see the budget before they spend it.

A straight line from 0 to 100 % ignores that most people do not work on Saturday. Measured on 8 earlier weeks of one account, the straight line was off by 64 to 76 % against the final value ([ADR 0003](docs/adr/0003-the-plan-follows-a-learned-weekly-rhythm.md)). The learned [rhythm](GLOSSARY.md#rhythm) takes that into account.

**Built to be safe**

- **Reads Claude Code's data, writes mostly its own.** It writes to its own data folder. `tokentempo setup` adds a statusline entry, a LaunchAgent, and the app in `~/Applications`, and writes down in `install.json` what it did so that `teardown` takes back no more.
- **No network by default.** The statusline needs none. The usage endpoint is opt-in, and the app has no network connection at all.
- **No credentials by default.** The Claude Code token is read only if you switch the endpoint on.
- **The guard never refuses a start.** It adds a hint or asks, fails open on any error and can be switched off ([ADR 0007](docs/adr/0007-the-guard-asks-never-denies-and-fails-open.md)).
- **Guard, MCP server and skill link are yours to switch on.** `tokentempo setup` does none of them without `--guard`, `--mcp` or `--skill-link`.

## What it does

- **[Fair pace](GLOSSARY.md#fair-pace) and forecast.** The target for now follows your weekly rhythm, and the [forecast](GLOSSARY.md#forecast) is a [blend](GLOSSARY.md#blend) of what earlier weeks still added and how strong this week is so far. A [band](GLOSSARY.md#band) says how sure it is; it narrows with every day until the reset. When Anthropic has announced that usage counts differently for a while, such as half rate over the holidays, earlier weeks are [converted](docs/forecast.md#announced-periods) to the rate of this one. It also finds such periods in your own data, says that a percent goes further or less far than usual, and converts those that went further [once they have ended](docs/forecast.md#converting-a-finished-detected-period).
- **Changed plans?** `tokentempo metering add` converts the earlier weeks to the new limit. It is worth it after a switch to a smaller plan ([own entries](docs/forecast.md#own-entries)).
- **Direction in arrow and word, never by color alone.** The [level](GLOSSARY.md#level) of the [factor](GLOSSARY.md#factor): `↗ room to spare`, `→ on pace`, `↘ ease off`, `■ limit reached`.
- **Weekly limit and, if your plan has one, the 5-hour window.**
- **Learns from day one.** With the first run of its collector it rebuilds a rough rhythm from the last 12 weeks of your session logs (the [cold start](GLOSSARY.md#cold-start)), as far as Claude Code still keeps them: it deletes logs after `cleanupPeriodDays`, 30 days by default, and `tokentempo doctor` points that out. A week you measured counts more, and a daily [benchmark](GLOSSARY.md#benchmark) replays each rule on your own weeks. [How the forecast improves](docs/forecast.md#how-the-forecast-gets-better-with-every-week). Replayed on nine real weeks, it was within about 10 % of the week end from day 4 on, roughly half the error of a straight-line estimate; on the first two days it gives a direction, not a number ([case study](docs/accuracy.md)).
- **A Mac app** with a menu bar item, a window, a Dock badge and notifications, with a section "What one percent buys" for the tokens a percent brought each week, built as a small Tauri shell that only reads what `tokentempo json` returns.
- **Costs per project, branch and role**, in the app and `json` also the estimated points of the weekly limit each project took, and an estimate of what a feature branch will take from the week (`budget --reserve-like`).
- **No tokens used.** It runs deterministically and starts no model request.

![The tokentempo window: weekly limit with the bar, the course of the week with the band, daily budget and pace](docs/images/app.png)

*The app with synthetic sample data. The window shows more below the cut: the 5-hour window, previous weeks and an hour-by-weekday heat map; costs and guard appear after you switch them on in the settings.*

## What it does not do

- It does not limit you. It shows, forecasts and at most asks; it never refuses a start or a request.
- It does not know how Anthropic computes the limit. It works with the percentage that is reported; token weights enter only as an estimate.
- It does not split by model. Usage from claude.ai and the desktop app counts toward the limit but is seen only through the reported percentage, not in the logs.
- It does not read message content. See [What it can reach](#what-it-can-reach).

## Data sources

Local sources come first, in a fixed order, and the network is a last resort that is off by default.

| Order | Source | Notes |
|---|---|---|
| 1 | Claude Code [statusline](GLOSSARY.md#statusline) (`rate_limits`) | Official, no extra request. Whole percent, updates while you use Claude Code. |
| 2 | Cache file of another statusline script | Read only. Has decimals, so it is preferred when fresh (`shared_caches`, empty by default). |
| 3 (opt-in) | `GET https://api.anthropic.com/api/oauth/usage` with Claude Code's OAuth token | Unofficial, rate limited, can change without notice. Off by default (`api_fallback`). |
| 4 | Last known value | Always there, with its age shown. |

If another statusline already queries the usage endpoint, enter its cache file with `tokentempo config shared_caches <path>`. The file must hold the endpoint's raw answer: `seven_day` and `five_hour`, each with `utilization` and `resets_at`. Details: [docs/data-sources.md](docs/data-sources.md#rank-2-cache-of-other-scripts).

Why in this order and what was rejected: [ADR 0001](docs/adr/0001-statusline-is-the-main-source-the-usage-endpoint-is-opt-in.md), [docs/data-sources.md](docs/data-sources.md).

> **Note on terms of service:** the usage endpoint is unofficial, off by default and can change without notice. Anthropic does not allow subscription tokens to be used by third-party tools. The endpoint only returns usage numbers and starts no model request, but it is still not an officially supported use. Whoever switches it on carries the risk for their account. Without it, tokentempo works from the statusline alone.

## Agents

Agents can read the budget and steer their model choice by it. Reference: [docs/cli.md](docs/cli.md), [docs/mcp.md](docs/mcp.md).

```text
Room to spare
  you see     ↗ 61 % ▸ 78 %
  agent gets  tokentempo budget --json
              → "level": "room", "decision_allowed": true

Tight week
  you see     ↘ 61 % ▸ 112 % · ▲ tight, brake on · Limit ~Fri 14:00
  guard asks  before an agent starts a subagent on opus:
              "Week tight (forecast 112 %, factor 0.89), run with an
              expensive model (opus). Start anyway?"
```

- **`tokentempo budget --json`:** per window used, forecast, factor and level, plus [`decision_allowed`](GLOSSARY.md#decision-allowed) and [`upgrade_allowed`](GLOSSARY.md#upgrade-allowed). Without fresh data its status is `unknown`, and readers then do not intervene.
- **[MCP server](GLOSSARY.md#mcp-server) (`tokentempo mcp`),** read only: `budget_status`, `costs`, `baseline_compare`, `reserve`, `rhythm` and `guard_stats`.
- **Guard (`tokentempo guard`),** a PreToolUse hook for the `Agent` tool. It adds a hint or asks, and it asks only for expensive model families (every one except haiku and sonnet, [ADR 0009](docs/adr/0009-expensive-means-every-family-except-haiku-and-sonnet.md)). `tokentempo guard-stats` shows what it did.
- **Stronger model only with proof.** `upgrade_allowed` stays false until the benchmark has shown the forecast hits on your own weeks ([ADR 0008](docs/adr/0008-upgrading-to-a-stronger-model-needs-proven-accuracy.md)).
- **`tokentempo doctor`** checks the setup (the installation, hook, guard switch, permission, MCP server, statusline, skill link, budget file, guard log, the folder of Claude Code, log retention, the hourly values from the logs, your own entries, the settings file), read only, exit 1 on an error.

The skill in [`skills/tokentempo/`](skills/tokentempo/SKILL.md) tells agents how to read these numbers and ends with an example policy: keep the planned model while the week has room, go one model step down and run agents one after another when it gets tight, and check `reserve` before a large piece of work. Rules of your own, for example in `CLAUDE.md`, take precedence.

## What it can reach

- **Reads:** the statusline JSON Claude Code passes in; from the session logs (`~/.claude/projects/**/*.jsonl`) only timestamps, token counts (thinking tokens included), model, git branch, the subagent flag, the working directory, effort, speed, agent role, skill, MCP server, entry point, and the message and request IDs that count a response once, never message text; for the cost report also `agentType` and `toolUseId` from subagent metadata. To name the project of a working directory, it looks for `.git` in folders inside your home and temp folders and reads at most 4 KB of a `.git` file. From Claude Code's `settings.json` it takes `cleanupPeriodDays`, to know from when on all logs were still there. If you switch the endpoint on: the Claude Code token, from the Keychain or `~/.claude/.credentials.json`. With `language` on `auto`, also the list of preferred languages of macOS.
- **Writes:** its own folder `~/Library/Application Support/tokentempo/` (state, history, benchmark, guard log), the statusline entry in `~/.claude/settings.json` with a backup (and, only with `--guard`, the guard hook), a LaunchAgent, and the app. The usage per hour, with project and branch names, stays in that folder for 400 days, next to a copy that a broken history is restored from; the names can be switched off and removed ([usage per hour](docs/privacy.md#usage-per-hour)). With `--mcp` it also registers the MCP server through `claude mcp add`, with `--skill-link` it links `~/.claude/skills/tokentempo`.
- **Network:** nothing, except the usage endpoint if you switch it on. The app's content security policy allows no network sources.
- **Processes:** the app starts only a fixed list of core calls, without a shell, with a time limit. If you already had a statusline, tokentempo runs that command and shows its output.

To check this on your Mac:

```bash
tokentempo doctor            # what is set up, read only
```

and [docs/privacy.md](docs/privacy.md) lists every file and every known limit. To report something it reads or sends beyond this, see [SECURITY.md](SECURITY.md).

## How it differs

Several tools show Claude usage. As of December 2026, from reading their code: a map, not a ranking. A cell says what an approach usually does (✓ does it, "some" some do, – usually not; a word names what it does instead), and a single tool can differ. Corrections are welcome.

| | Count logs | Ask the endpoint | Read the statusline | tokentempo |
|---|---|---|---|---|
| Share of the limit as Anthropic counts it | some | ✓ | ✓ | ✓ |
| No stored login token by default | ✓ | – | some | ✓ |
| Forecast for the end of the week | – | straight line | straight line | ✓ |
| Learns your weekly rhythm | – | – | – | ✓ |
| Band: how sure the forecast is | – | – | – | ✓ |
| Budget as a command or MCP tool for agents | some | some | – | ✓ |
| Asks before a costly subagent starts | – | – | – | ✓ |
| Menu bar app | – | ✓ | – | ✓ |

The tools read: [ccusage](https://github.com/ccusage/ccusage) and [Claude Code Usage Monitor](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor) (count logs), [Claude Usage Tracker](https://github.com/hamed-elfayome/Claude-Usage-Tracker), [ClaudeBar](https://github.com/tddworks/ClaudeBar) and [CodexBar](https://github.com/steipete/CodexBar) (ask the endpoint), [ccstatusline](https://github.com/sirmalloc/ccstatusline) (reads the statusline).

Behind the cells: "straight line" means used share divided by the share of the window that has passed, so nights and weekends count as time. CodexBar learns a weekly curve, but only for Codex; for Claude it uses the straight line. The Usage Monitor counts logs by default and can capture the statusline `rate_limits` and, with a switch, ask the endpoint; its forecast covers the 5-hour window, and the week shows only as the reported percentage. ccstatusline takes the statusline first and asks the endpoint with the stored token when a widget needs a field the statusline lacks. ccusage reports tokens and cost, and projects only the 5-hour block against a limit you give it. Some of these tools do far more than tokentempo does (many providers, spend, accounts); the table compares only what this one is for.

**When something else fits.** If you want tokens and cost per day, [ccusage](https://github.com/ccusage/ccusage) does that well. If you use several AI services and want one menu bar for all of them, [CodexBar](https://github.com/steipete/CodexBar) covers many. If you only want the current percentage and the reset time in a terminal line, [ccstatusline](https://github.com/sirmalloc/ccstatusline) is a configurable statusline.

**Who this is for.** Someone on a Claude subscription with Claude Code on a Mac, who hits the weekly limit now and then or wants to avoid it, and perhaps starts subagents that should know the budget.

## Limits

- **macOS only,** 13 or newer; the login item needs `SMAppService`. The core is Python and would run elsewhere, but the app, `setup` and the data sources are written for the Mac.
- **A Claude subscription used with Claude Code.** The statusline carries the limits only for subscription logins.
- **The forecast needs weeks.** In the first week it rests on a rough rhythm from your logs. Measured on 8 earlier weeks of one account, the error was 65 to 72 % in hours 1 to 3 of the week and 35 to 49 % in hours 4 to 6; the band says so.
- **The cold start sees only the logs Claude Code still keeps.** By default it deletes after 30 days (`cleanupPeriodDays`), so a first start reads about 4 of the 12 weeks unless you raise the value; logs already deleted do not come back.
- **The unofficial endpoint can change.** If it does, the statusline keeps working.
- **The app is signed ad hoc and not notarized** ([ADR 0016](docs/adr/0016-ad-hoc-signature-with-a-fixed-identifier.md)): it has no developer ID. Installed with Homebrew it carries no quarantine mark (`xattr -l` shows none), so macOS does not check it when it starts ([ADR 0024](docs/adr/0024-the-formula-ships-the-app-prebuilt.md)).
- **The guard needs Claude Code's `Agent` event.** An environment that does not pass that event on to hooks runs without the guard.

Known limits of what is read: [docs/privacy.md](docs/privacy.md#known-limits).

## Tested on

tokentempo has been tried by hand on the setup below and on no other. It most likely runs on other Macs and macOS versions, but that is a guess, not a test.

| Mac | macOS | Claude Code | Python | Date | What was tried |
|---|---|---|---|---|---|
| MacBook Air (Mac14,15), Apple silicon | 15.7.3 | 2.1.341 | 3.11 and the system 3.9 | December 2026 | Install, statusline, collector, app build and login item, MCP server, guard, `doctor`, uninstall |

The gaps are macOS 13, 14 and 26, Intel Macs, other plans and a fresh account. A short "works on my Mac" with the output of `tokentempo doctor` helps most; [CONTRIBUTING.md](CONTRIBUTING.md) says how.

## Uninstall

With Homebrew run `tokentempo teardown` first, then `brew uninstall tokentempo`. From a clone:

```bash
./uninstall.sh           # tokentempo teardown: keeps the usage history
./uninstall.sh --purge   # tokentempo teardown --purge: deletes everything, including the Mac app
```

`tokentempo teardown --dry-run` shows what it would remove. It quits a running app, removes its login item, the LaunchAgent, the statusline entry (your earlier statusline comes back) and the program files, and takes back the guard hook, the MCP entry and the skill link if `setup` wrote them. `--purge` also deletes `~/Applications/TokenTempo.app` and the data folder. An entry you made by hand stays: `claude mcp remove tokentempo` and delete `~/.claude/skills/tokentempo`.

## Design notes

The decisions behind it, most of them out of a defect or a measurement. Each is an [ADR](docs/adr/) with the options that were rejected.

- [Statusline first, endpoint opt-in](docs/adr/0001-statusline-is-the-main-source-the-usage-endpoint-is-opt-in.md): the statusline is official and free, but whole percent and about a point behind; the endpoint costs a request per poll and a token.
- [The `/usage` fallback was removed](docs/adr/0002-the-usage-fallback-was-removed.md): measured with Claude Code 2.1.337, print mode returns no percentages, and of 73 stored samples none came through it.
- [A learned weekly rhythm](docs/adr/0003-the-plan-follows-a-learned-weekly-rhythm.md): the straight line was off by 64 to 76 % on 8 weeks of one account.
- [The week end is a blend](docs/adr/0004-the-week-end-is-forecast-from-a-blend.md): mean error 15.9 % against 27.2 % for the share alone and 52.0 % for the amount alone, on ten log weeks.
- [The band narrows by days](docs/adr/0005-the-band-narrows-by-days-until-the-reset.md): widths from earlier weeks at the same hour rested on 2 to 7 weeks each, too thin.
- [`reserve-like` estimates despite no model split](docs/adr/0006-reserve-like-estimates-despite-no-model-split.md): a missing split hits both sides alike, and the result is always labelled an estimate.
- [The guard asks, never denies](docs/adr/0007-the-guard-asks-never-denies-and-fails-open.md): in `claude -p`, `ask` shows no dialog and the start is refused, so unattended it becomes a hint.
- [A stronger model needs proven accuracy](docs/adr/0008-upgrading-to-a-stronger-model-needs-proven-accuracy.md): confidence counts material, not hits.
- ["Expensive" is every family but haiku and sonnet](docs/adr/0009-expensive-means-every-family-except-haiku-and-sonnet.md): a list of expensive ones missed every new model.
- [The app talks to the core only through the CLI](docs/adr/0010-the-app-talks-to-the-core-only-through-the-cli.md): a new core keeps working with the same app.
- [No free `exec`](docs/adr/0011-no-free-exec-a-fixed-list-in-the-shell.md): the earlier artifact could run any shell command; the shell now has a fixed list.
- [Tauri, not Swift](docs/adr/0012-tauri-not-swift.md): a trial before building, all nine checkpoints held.
- [No bundler, no framework](docs/adr/0013-no-bundler-no-framework-node-only-for-tests.md): what is in the repository is what runs.
- [Setup runs in the terminal](docs/adr/0014-setup-runs-in-the-terminal-not-from-the-app.md): macOS protects Documents, and a new signature would ask again after every build.
- [Setup is a command of the core](docs/adr/0023-setup-is-a-command-of-the-core.md): a script in a clone cannot install a core that came without one, and a copy next to the origin keeps the hooks working after the origin is gone.
- [The login item uses `SMAppService`](docs/adr/0015-the-login-item-uses-smappservice.md): System Settings showed "tokentempo-app" with a generic icon.
- [Ad hoc signature, fixed identifier](docs/adr/0016-ad-hoc-signature-with-a-fixed-identifier.md): measured, the login item broke with every build before.
- [The JSON contract is in English](docs/adr/0017-the-json-contract-is-in-english.md): `unknown` meant two things, so the placeholder became `missing`.
- [Identifiers follow the GitHub account](docs/adr/0018-identifiers-follow-the-github-account.md): there is no domain of its own.
- [No migration code](docs/adr/0019-no-migration-code-in-the-repository.md): one machine had old data.
- [The app's language comes from the core](docs/adr/0020-the-apps-language-comes-from-the-core.md): one source, so statusline and app cannot disagree.
- [Weeks at the limit count with their demand](docs/adr/0028-weeks-at-the-limit-count-with-their-demand.md): a week that stopped at 100 % is not one that needed nothing more; continuing it lowered the error of later weeks by 21 to 25 % in a simulated history with twice the usage.
- [Past weeks are converted by a shipped list of periods](docs/adr/0029-past-weeks-are-converted-by-a-shipped-list-of-periods.md): a week at half rate is not a quiet week, and the cause cannot be read from the numbers.

## Contributing

New here? Ideas, questions and a quick "works on my setup" are all welcome. Here's how: [CONTRIBUTING.md](CONTRIBUTING.md). The terms used here are defined once, in the [glossary](GLOSSARY.md); the rest of the documentation is indexed in [docs/README.md](docs/README.md).

```bash
scripts/check.sh            # core under python3 and /usr/bin/python3, interface with Node, shell with Cargo
```

## License

[MIT](LICENSE).

The Mac app in the release archive carries the licence notices of the Rust crates inside it in `TokenTempo.app/Contents/Resources/LICENSES.txt`, starting with the licence of this repository.
