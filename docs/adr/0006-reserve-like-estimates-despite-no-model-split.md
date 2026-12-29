# `reserve-like` estimates a share of the limit although the calibration cannot split by model

`budget --reserve-like BRANCH` estimates what share of the weekly limit the work on a feature branch will use: the weighted tokens of the branch divided by the weighted tokens of a typical week, times the limit percent of that week. It is an estimate and is always labelled as one.

A share of the limit is deliberately not given as a measured value. The calibration (session logs against observed percent) does not weight by model, although Opus, Sonnet and Haiku strain the limit differently, and it sees only Claude Code, not claude.ai or the desktop app. For `--reserve-like` an estimate is still justifiable, for three reasons:

- Numerator (tokens of the branch) and denominator (tokens of the typical week) are weighted the same way (cache reads 0.1) and come from the same logs. A missing model split hits both sides alike, so the error largely cancels as long as the branch has a similar model mix to the week. It stays an uncertainty, above all for branches with much Opus or much subagent work.
- The result is not a share in tokens but a factor for a decision: does the work fit into the week? The order of magnitude is enough for that.
- The output is always marked as a rough estimate (`estimate: true`, the sentence "rough estimate"). Under 5 measured features there is no number, and without calibration, without a budget or without a branch found there is none either. The skill asks to name the number as an estimate.

The factor "percent of the limit per week" comes from the calibration of the forecast; without it the result would only be a share of an average week, not of the limit. "Typical" is the median of the reconstructed earlier weeks (up to 8), converted with the same `k` as the hatched earlier weeks of the forecast (measured hours of finished weeks; in the cold start the current week).

## Points per project in `json`

`costs.projects` in `json` shares the points measured in a week out over the projects, by their weighted tokens in the [usage per hour](../privacy.md#usage-per-hour). The measured points stay what they are, and no cost is turned into a measured percentage: each project's figure is an estimate and is marked as one (`estimate: true`), for the reasons above and with the same two gaps. Usage on claude.ai and in the desktop app is spread over all projects, and projects with much Opus tend to come out too low. The week is cut where a percent brought another amount of tokens (a detected period or a converted one), so that the gap does not move points from one time into another. Under 10 measured points there is no figure. `costs --json` and the MCP server do not carry it.

## Considered Options

**Giving no number at all** until the calibration weights by model was rejected: the estimate is enough for a yes-or-no decision on whether work fits.

**Giving the share as a measured value** was rejected for the reasons above.

## Consequences

The number can exceed 100 when the branch used more than a typical week. Agents are told to quote it as an estimate.
