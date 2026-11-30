---
name: tokentempo
description: Read the Claude subscription budget from the tokentempo MCP tools (budget_status, rhythm, costs). Use when a model choice, a parallel agent start or the timing of large work depends on how much budget is left.
---

# Reading the tokentempo budget

tokentempo forecasts the weekly and 5-hour limits of the Claude subscription. Its MCP server is read-only; every
tool returns the same JSON as the matching command.

## Tools

| Tool | Returns | Command |
|---|---|---|
| `budget_status` | budget state per window and the decision flags | `tokentempo budget --json` |
| `rhythm` | usual weekly rhythm as heatmap data, `null` without data | field `rhythm` of `tokentempo json` |
| `costs` | weighted and raw tokens of the last 14 days per project and branch (shared branches as "ohne Feature", no branch as "ohne Branch"), split by model family and main session vs. subagent, plus per agent role | `tokentempo costs --json` |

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
4. **`lage`** is the factor in words, with hysteresis so it does not flicker near a boundary: `room` (factor
   ≥ 1.25), `onpace` (1 to 1.25), `ease` (below 1: the limit would be reached before the reset), `limited`
   (limit reached), `early` (too early in the window to judge).
5. **`tightest`** names the window that limits now (`week` or `five`); argue with that window. It is `null`
   when no window counts yet. The 5-hour window counts only from 20 % of its time on, and its `confidence` is
   always 0, so decisions rest on the week.
6. **`upgrade_allowed`**: only when `true` may the budget be a reason to pick a stronger model. It requires
   `decision_allowed`, week `lage` `room` and measured forecast accuracy, so it stays `false` for the first weeks.
7. **`hint`** per window: its forecast is at or above 90 % of the limit.

## Reading `rhythm`

`matrix[weekday][hour]` with Monday = 0 and local hours. Without `source`, a cell is the average increase of the
weekly usage in percentage points in that hour. With `source: "logs"` the rhythm is estimated from session log
activity in relative units: compare cells only, and name it an estimate.

## Wording

Every forecast is an estimate. Name the window and the factor ("week: factor 1.1, on pace"), mark estimates as
estimates, and quote `confidence` when a decision rests on it.
