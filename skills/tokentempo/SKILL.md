---
name: tokentempo
description: Read the Claude subscription budget from the tokentempo MCP tools (budget_status, rhythm, costs, baseline_compare, reserve, guard_stats). Use when a model choice, a parallel agent start or the timing of large work depends on how much budget is left.
---

# Reading the tokentempo budget

tokentempo forecasts the weekly and 5-hour limits of the Claude subscription. Its MCP server is read-only; every
tool returns the same JSON as the matching command. Terms such as factor, level, window, confidence and hint are
defined once in the [glossary](https://github.com/muellerei/tokentempo/blob/main/GLOSSARY.md); the notes below say how to act on them.

## Tools

| Tool | Returns | Command |
|---|---|---|
| `budget_status` | budget state per window and the decision flags | `tokentempo budget --json` |
| `rhythm` | usual weekly rhythm as heatmap data, `null` without data | field `rhythm` of `tokentempo json` |
| `costs` | weighted and raw tokens of the last `days` days (input, default 14, fractions work: 0.25 = 6 hours) per project and branch (main and shared branches have `kind` `no_feature`, no branch `kind` `no_branch`, both with `feature: null`), split by model family and main session vs. subagent, plus per agent role (`unknown` for a role without agent type). Compact: sums over everything, the biggest 10 features and roles (`features_total`, `features_omitted`, `roles_omitted` say what is left out). For details pass `days`, `project`, `branch` or `limit` (0 = all); the answer for everything can exceed what Claude Code attaches | `tokentempo costs --json [--days N] [--limit N] [--project PATH] [--branch BRANCH]` |
| `baseline_compare` | model family shares now next to the baseline recorded before agent steering: per role (`main`, `subagent`) and family `before`, `now` (fractions) and `diff_pp` (percentage points), plus both windows; input `days` (default: the baseline window). `status` `no_baseline` or `invalid_baseline` without a usable baseline | `tokentempo costs --compare-baseline --json [--days N]` |
| `guard_stats` | how often the budget guard did nothing, hinted or asked at subagent starts: counts per decision, requested model family and level, and decision by family; input `days` (default 7, at most 35) | `tokentempo guard-stats --json [--days N]` |
| `reserve` | week factor after using a planned share of the weekly limit: input `reserve` (percentage points) or `branch` (share estimated from that feature branch's tokens, optional `project`, `days`) | `tokentempo budget --reserve N --json` or `--reserve-like BRANCH --json` |

## Reading `budget_status`

Apply every rule, in this order:

1. **`status`**: with `unknown`, the budget says nothing. Decide as if tokentempo were absent and say that the
   budget is unknown.
2. **`decision_allowed`**: only when `true` may the budget change a model choice or a decision to start agents.
   When `false` (early in the week or low `confidence`), report the numbers as information only.
3. **Factor, not percent**: `factor` per window is what still fits in the limit divided by the usage expected at
   the usual pace. Above 1 there is room, below 1 it gets tight. `used_pct` alone says nothing about tightness:
   60 % on Monday is tight, 60 % on Friday is room. `factor: null` means no further usage is expected (for
   example 0 % used); that window does not limit.
4. **`level`** is the factor in words, with hysteresis so it does not flicker near a boundary: `room` (factor
   ≥ 1.25), `onpace` (1 to 1.25), `ease` (below 1: the limit would be reached before the reset), `limited`
   (limit reached), `early` (too early in the window to judge).
5. **`tightest`** names the window that limits now (`week` or `five`); argue with that window. It is `null`
   when no window counts yet. The 5-hour window counts only from 20 % of its time on, and its `confidence` is
   always 0, so decisions rest on the week.
6. **`upgrade_allowed`**: only when `true` may the budget be a reason to pick a stronger model. It requires
   `decision_allowed`, week `level` `room` and measured forecast accuracy, so it stays `false` for the first weeks.
7. **`hint`** per window: its forecast is at or above 90 % of the limit.
8. **`limit_at`** per window (Unix seconds or `null`): the estimated time the limit is reached at the usual
   pace. It is an estimate; compare it with `reset_at` when you quote it ("limit around Thu 14:00, reset Fri
   09:00"). `null` means no limit is expected before the reset (also `null` when `level` is `limited`, the limit is already reached).
9. **`metering`** on the week window: usage periods behind the forecast. `factor` is how much usage counts
   now against normal (0.5: half), `periods` lists those that touch the running week, and own entries that ended before it within the last 70 days, with `source` (`announced` by
   Anthropic, `own` by the user with `metering add`, or `detected` in the user's own data after it ended) and `phase`
   `upcoming`, `running` or `ended`, `changes` lists the user's lasting changes (`start`, `factor`, on top of the
   periods), and `repriced_weeks` counts the past weeks converted to the running week's rate. Use it to explain why a forecast changed. `null` means no period plays a part.
10. **`percent_change`** on the week window: in the user's own data, one percent of the limit brought more (`ratio`
    above 1) or fewer (below 1) tokens than usual, since `from` (`phase` `running`) or until `until` (`ended`). The
    cause is unknown: do not name one. `null` means nothing stands out.

## Reading `reserve`

- `factor` reads like the week `factor` of `budget_status`, but for the week after the planned work: above 1 the
  work fits, below 1 it would make the week tight, `0` means it would use up the limit. `factor_now` is the
  factor without the work. `factor: null` means no number: say so, do not make one up.
- With `branch` the share is a **rough estimate** (`estimate: true`, `note: "rough estimate"`). Always call it
  an estimate and never quote `reserve_pct` as exact. It rests on tokens of Claude Code only, without a split by
  model.
- `status` other than `ok` means no value: `no_basis` (under 5 measured features: no basis, do not guess),
  `no_calibration`, `branch_not_found`, `ambiguous` (name `project`), `unknown` (decide nothing from the budget).
- The same rules as for `budget_status` apply: act on the factor only if `decision_allowed` is `true`.

## Reading `guard_stats`

- A look back, not a basis for today's decision: it counts what the guard did at subagent starts in the window.
  Say which window you quote (`window_days`). That is the requested window, not the coverage: the log held only 7
  days before the decision was logged, so the numbers cover the time since `oldest_ts` (oldest counted start,
  `null` without starts).
- `decisions`: `none` (did nothing), `hint`, `ask` (question), `ask_unattended` (question without a dialog, which
  came out as a hint), `missing` (lines from before the decision was logged). A high `missing` share means the
  window still reaches back to old lines; do not read it as a decision.
- `families` is the family the start asked for (`unknown`: model not determinable), not the one that ran. `levels`
  is the level of the tightest window at the start. `decision_by_family` crosses both.
- With `starts: 0` there is nothing to judge; say so instead of reading zeros as "the guard never intervened".

## Reading `rhythm`

`matrix[weekday][hour]` with Monday = 0 and local hours. Without `source`, a cell is the average increase of the
weekly usage in percentage points in that hour, at the normal rate even where an announced period changed what
was reported. With `source: "logs"` the rhythm is estimated from session log
activity in relative units: compare cells only, and name it an estimate. `own_days` then counts the days of own
measurement so far; the own rhythm takes over at 14.

## Example policy

The rules above say how to read the numbers; what to do with them is the user's choice. Rules of the user or the
project (for example in `CLAUDE.md`) win over this section. Without such rules, act like this:

1. **Gate first.** With `status` `unknown` or `decision_allowed` `false`, choose models and agents as you would
   without tokentempo.
2. **Act on the week `level`:**
   - `room`: keep the planned model. Move one step up (for example from sonnet to opus) only when
     `upgrade_allowed` is `true` and the task gains from it.
   - `onpace`: keep the planned model and the planned number of agents.
   - `ease`: move work that allows it one step down (opus to sonnet, sonnet to haiku, never below haiku), and
     run agents one after another instead of in parallel.
   - `limited`: the limit is reached. Start no work that needs it; name `reset_at` instead.
   - `early`: too early to judge, as in rule 1.
3. **Before a large piece of work,** call `reserve` with the planned share or a similar branch. If its `factor` is
   below 1, say so and ask before you start.
4. **Say what you changed** in one line with window, factor and choice ("week: factor 0.9, ease: ran the review
   on sonnet").

## Wording

Every forecast is an estimate. Name the window and the factor ("week: factor 1.1, on pace"), mark estimates as
estimates, and quote `confidence` when a decision rests on it.
