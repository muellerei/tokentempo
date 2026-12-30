# MCP server

`tokentempo mcp` (the MCP server) lets an agent ask tokentempo about your Claude subscription budget instead of guessing. It is read
only, runs locally and makes no network connection: the tools read what tokentempo already stored on your Mac (budget
state, session history, guard log).

## What it is for

Each tool answers one kind of question. Every answer is a hint for the agent, not an order.

| Question | Tool |
|---|---|
| Is there budget left before I pick a bigger model or start more subagents? | `budget_status` |
| Does a large piece of work still fit into this week? | `reserve` |
| Which feature, role or model family used the most tokens? | `costs` |
| Did model choices shift since agent steering was introduced? | `baseline_compare` |
| How often did the guard hold back a subagent start? | `guard_stats` |
| When am I usually inactive, so a long run does not collide with my own peak? | `rhythm` |

The budget may only influence a decision when [`decision_allowed`](../GLOSSARY.md#decision-allowed) is `true`. Without enough data it is `false`, and
the agent should report the numbers as information only.

## Setup

Install the core first ([installation.md](installation.md)), then register the server once:

```bash
claude mcp add --scope user tokentempo -- "$HOME/Library/Application Support/tokentempo/bin/tokentempo" mcp
```

**Scope.** `costs` and `reserve` hand every connected agent the project paths and branch names of all projects in the
window, with token sums (never message content). The window is 14 days unless the agent passes `days` (up to 3650).
With `--scope user` that holds for every Claude Code session, also in projects that should not see each other. If that is
not what you want, register with `--scope project` or `--scope local`. Details: [privacy.md](privacy.md).

**Check.** In a new Claude Code session, `/mcp` lists `tokentempo` with its six tools. `tokentempo doctor` also checks
that the server is registered (it reads only whether the entry exists in the `.claude.json` your sessions read).

**Remove.**

```bash
claude mcp remove --scope user tokentempo
```

Use the same `--scope` you registered with.

## Tools

The answers are the same JSON as the matching command, so an agent and you see identical numbers. The fields are
described once, in [cli.md](cli.md); follow the link instead of looking for them here.

| Tool | Purpose | Inputs (all optional unless noted) | Fields |
|---|---|---|---|
| `budget_status` | budget state per window, tightest window, decision flags | none | [budget --json](cli.md#budget---json-contract-for-agents) |
| `reserve` | week factor after a planned consumption | exactly one of `reserve` (percentage points of the weekly limit) or `branch` (share estimated from that feature branch); with `branch` also `project`, `days` | [budget --reserve](cli.md#budget---reserve-and---reserve-like-factor-after-a-planned-use) |
| `costs` | tokens per project, branch and role of the last `days` days (default 14), compact | `days` (fractions work, 0.25 = 6 hours; at most 3650), `limit` (0 = all), `project`, `branch` | [costs](cli.md#costs-costs-per-feature-and-role) |
| `baseline_compare` | model family shares now next to the recorded baseline | `days` | [costs --compare-baseline](cli.md#costs---compare-baseline-comparison-with-the-baseline) |
| `guard_stats` | guard decisions at subagent starts | `days` (default 7, at most 35) | [guard-stats](cli.md#guard-stats-looking-back-at-the-guard) |
| `rhythm` | usual weekly rhythm as heatmap data, `null` without data | none | [rhythm](cli.md#rhythm-fields) |

## Examples

Questions you can put to an agent, and what it reaches for:

- "Can I afford Opus for this refactor?" The agent calls `budget_status`, looks at the week and at `upgrade_allowed`,
  and picks the model.
- "Would a feature like `feature/search` still fit into this week?" `reserve` with `branch: "feature/search"`. The
  result is a rough estimate and says so (`"estimate": true`).
- "Which role burned the most tokens on `feature/search`?" `costs` with `project` and `branch`.
- "How many tokens went in the last six hours?" `costs` with `days: 0.25`.
- "Are subagents still running mostly on the expensive model?" `baseline_compare`, after a baseline was recorded with
  `tokentempo costs --baseline`.
- "How often did the guard ask in the last four weeks?" `guard_stats` with `days: 28`.
- "When is a quiet hour for a long test run?" `rhythm`, then pick a low cell in the matrix.

The skill in `skills/tokentempo` explains how to read each field, so the agent does not have to infer it. Link it once
as described in [installation.md](installation.md#mcp-server-and-skill-for-agents), and the agent loads it when a
model choice or a parallel start depends on the budget. The server also sends a short version of the same advice with
the `initialize` answer.

## How it works

- **Transport.** stdio, one JSON-RPC 2.0 message per line, written with the Python standard library. An MCP SDK would
  need Python 3.10, while the installer only guarantees 3.9. The server needs no extra packages.
- **Read only.** All tools carry the read-only hint. The only thing the server may do besides reading is refresh its own
  cache of the budget state (`budget.json`) in the tokentempo data folder when `budget_status` or `reserve` find it stale.
- **Errors.** A tool that fails (invalid input, unreadable data file) answers with `isError: true` and a message, and the
  session goes on. An unknown tool name is a protocol error.
- **Detected periods.** `budget_status` also carries `percent_change` for the week: whether one percent recently
  brought more or fewer tokens than usual, found in your own data, without a cause
  ([fields](cli.md#percent-change)).
- **Converted periods.** `budget_status` says for the week which [announced periods](forecast.md#announced-periods),
  [finished detected periods](forecast.md#converting-a-finished-detected-period) and
  [entries of the user](forecast.md#own-entries) the forecast takes into account
  (`metering`, fields in [budget --json](cli.md#budget---json-contract-for-agents)), so an
  agent can explain why a forecast changed.
- **When to trust it.** `budget_status` and `reserve` are only a basis for decisions when `decision_allowed` is `true`.
  With `status: unknown` the budget says nothing, and an agent should decide as if tokentempo were absent.
