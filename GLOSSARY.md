# tokentempo

tokentempo forecasts how much of a Claude subscription limit you will have used at the next reset, and tells people and agents how fast they may go. This file is the one place where its terms are defined; README, `docs/`, the skill and the help texts link here instead of explaining them again. Where a term has a field in the JSON output, the entry names it.

## Naming

<a id="tokentempo"></a>**tokentempo**:
The name of the tool: core, command, repository, package, data folder. The Mac app alone is written with capitals, like Visual Studio Code and its command `code`: "TokenTempo" is the Mac app, "tokentempo" is everything else.
_Avoid_: Token Tempo, token-tempo

<a id="core"></a>**core**:
The Python package in `src/tokentempo` that reads the data, computes every number and prints it as text or JSON. Every other part only reads what the core returns.

<a id="app"></a>**app**:
The Mac app, a small Tauri shell around a web interface. It shows what `tokentempo json` returns and computes nothing itself.
_Avoid_: shell (means the Tauri part only), frontend

## Windows and usage

<a id="window"></a>**window**:
One rate limit period of the subscription: `seven_day` (the week) or `five_hour`. A window ends at its **reset** (`resets_at`) and starts one window length earlier (`starts_at`).
_Avoid_: limit period, quota

<a id="week"></a>**week**:
The `seven_day` window, 168 hours (`WEEK_HOURS`). The week is the window all agent decisions rest on, because only it has a learned rhythm.
_Avoid_: weekly cycle

<a id="five-hour-window"></a>**five-hour window**:
The `five_hour` window. It is forecast by a straight line only, has no rhythm, and counts only when the plan reports it.

<a id="used"></a>**used**:
The share of a window's limit already consumed, in percent of the limit (`used`, `used_pct`).
_Avoid_: usage (as a number), consumption

<a id="elapsed"></a>**elapsed**:
The share of a window's time already passed, in percent (`elapsed`, `elapsed_pct`).

<a id="snapshot"></a>**snapshot**:
The usage of all known windows at one moment, with its `source` and the plan label if the source knew it. The core keeps the latest one and writes a sample into the history only when the values change.
_Avoid_: reading, measurement (a measured sample is one value of the history, not the snapshot)

<a id="source"></a>**source**:
Where a snapshot came from: `statusline` (Claude Code's statusline JSON, the main source), `shared-cache` (a file another script already filled with the usage endpoint's response) or `api` (the opt-in usage endpoint).

<a id="origin"></a>**origin**:
The folder `setup` takes the installed core from: the clone, or Homebrew's `opt/tokentempo/libexec`. It is recorded in `install.json` (`origin` and `origin_path`). Not the **source** of a snapshot, which says where a measured value came from.

<a id="statusline"></a>**statusline**:
The command Claude Code runs after each answer. tokentempo registers itself there, receives the limits in its input, and may append a warning segment to the line.

<a id="collector"></a>**collector**:
The background run (`collect`, started by launchd) that fills the snapshot when the statusline is silent, runs the **benchmark** once a day, keeps the **usage per hour** and writes the hourly values of the **cold start** from it. Its state is `collector.json`.

<a id="session-logs"></a>**session logs**:
Claude Code's own transcript files. tokentempo reads only timestamps, token counts and metadata such as model, branch, working directory and the subagent role, never message text.

<a id="usage-per-hour"></a>**usage per hour**:
What the tokens of each hour were used for, kept from the session logs for 400 days in `history.sqlite3`: raw token sums and responses per folder, project, branch, model and further labels (table `usage_hours`). It is stored unweighted and not shown anywhere itself; `session_history.json` holds its weighted sum per hour.
_Avoid_: hourly history, harvest (the run that fills it), session history (that is `session_history.json`)

<a id="project"></a>**project**:
In the usage per hour, the repository a working directory belongs to: the nearest folder upwards with `.git`, for a worktree its main repository, else the folder itself. The cost report still groups by working directory; its field `projects` in `json` groups by project and estimates for each its **points per project**.

<a id="points-per-project"></a>**points per project**:
The estimated share of the percentage points measured in a week that falls to one **project**, by its **weighted tokens** (`costs.projects[].points` in `json`). Always an estimate (`estimate`), none under 10 measured points.
_Avoid_: project usage, cost in percent

## Forecast

<a id="forecast"></a>**forecast**:
Where the window is expected to stand at its reset, in percent of the limit (`point`; `forecast_pct` in the budget). It may exceed 100.
_Avoid_: prediction, projection, forecast at reset

<a id="factor"></a>**factor**:
How much of the expected remaining usage still fits into the limit: (100 minus `used`) divided by (`point` minus `used`) (`pace_factor`), 0 once the limit is reached. 1 lands exactly on 100 %, 0.5 asks for half the pace, above 1 there is room. `null` while the **level** is `early` and when no further usage is expected.
_Avoid_: pace factor, speed, rate

<a id="level"></a>**level**:
The factor in words, with the boundaries 1 and `ROOM_FACTOR` (1.25): `room` (1.25 and above), `onpace` (1 up to 1.25), `ease` (below 1: the limit would be reached before the reset), `limited` (limit reached), `early` (too early to judge). In the budget a level changes only when the factor is clearly past a boundary (`FACTOR_MARGIN`, 0.05), so it does not flicker. In `json` the same word is called `status` of a window.
_Avoid_: status (of a window), direction, state

<a id="early"></a>**early**:
The level of a window that cannot be forecast yet: the **blend** has no value (nothing used while the **typical level** is under its floor, or no past weeks), and no **share** value stands in. No decision rests on an early window.
_Avoid_: too early

<a id="tight"></a>**tight**:
A window whose factor is below 1, that is level `ease`. `tightest` names the counting window with the smallest factor (a window at `limited` counts as smallest); early windows, and the five-hour window before `FIVE_HOUR_MIN_ELAPSED_PCT` (20 %), do not count.
_Avoid_: scarce, critical

<a id="band"></a>**band**:
The range around the forecast: `low` to `high`, and the curve between them over the hours (`band`). Its half width is at least `MIN_HALF_WIDTH` (2 points) and follows the days left to the reset: a table (`ERROR_BY_DAY`) at first, mixed more and more with the error the **benchmark** measured on your own weeks. The upper edge is never below the **share** value.
_Avoid_: range, interval, corridor

<a id="blend"></a>**blend**:
The forecast of the week: usage so far plus the typical rest, scaled by how this week runs compared with a typical one, `used + rest * (used / typical)^beta`, with `BLEND_BETA` fixed at 0.5 and at most `MAX_BLEND_WEEKS` (10) past weeks. It divides by the **typical level**, but by at least `MIN_SHARE` (3 %) of the mean week end, so one quiet hour of the past weeks cannot swing the forecast. It needs at least one past week with usage, and gives no value while nothing is used and the typical level is under that floor.
_Avoid_: mix, mixture

<a id="share"></a>**share**:
The forecast that assumes this week keeps its share of the learned weekly profile: `used` divided by the profile's share at this hour. It is a fallback point only without comparable past weeks, after `EARLY_ELAPSED_PCT` and from a profile share of `MIN_SHARE` (3 %); the upper band edge also takes it as a floor.
_Avoid_: proportion

<a id="amount"></a>**amount**:
The benchmark candidate that adds the typical rest to the usage so far and ignores how this week runs (the blend with beta 0).

<a id="typical-level"></a>**typical level**:
The mean height of the past weeks at the current hour (`typical_now`), the value the blend divides by (with a floor, see **blend**). `typical_now_estimated` says that the value of a week behind it is estimated at that hour (before its measurement began, or after it hit the limit, see **stopped week**), `typical_weeks` over how many weeks it is the mean. After a stopped week or around an **announced period** the level can exceed 100.
_Avoid_: usual, typical share

<a id="fair-pace"></a>**fair pace**:
Where usage should stand now if the window ended exactly on 100 %, shaped by the learned weekly rhythm instead of the clock (`target_now`, curve `fair_curve`). Without a learned rhythm the pace is even.
_Avoid_: plan, target, plan to 100 %

<a id="limit-time"></a>**limit time**:
The estimated time the forecast curve reaches 100 % before the reset (`limit_at`), `null` if it does not.

<a id="rhythm"></a>**rhythm**:
How a week's usage is spread over weekday and hour: a 7 by 24 matrix (`rhythm`), Monday first, local hours. From measured weeks it holds points of the limit per hour; with `source` `logs` it is estimated from session-log activity and only cells within it can be compared. Measured points are those of the normal rate (see **announced period**).
_Avoid_: heat map (that is its picture), profile (the cumulative curve built from the same weeks)

<a id="profile"></a>**profile**:
The cumulative curve of a typical week: the share of a week's usage reached by each hour, averaged over the even-pace prior and the learned weeks with weights, never falling and exactly 1 at hour 168. The **fair pace** and the **share** read from it.
_Avoid_: rhythm (that is the weekday and hour matrix built from the same weeks)

<a id="reserve"></a>**reserve**:
A planned share of the weekly limit, in points, and the week factor that would remain if it were used up (`budget --reserve`, `reserve_pct`). `--reserve-like BRANCH` estimates the share from a feature branch's tokens and is always a rough estimate (`estimate`).

## Learning

<a id="measured-week"></a>**measured week**:
A past window with at least one sample of its own; its end is its last measurement. It counts as **fully observed** (`weeks_of_history`) if measuring began within `MAX_FIRST_SAMPLE_DELAY_HOURS` (48) of the start or below `MAX_FIRST_SAMPLE_USED_PCT` (10 %) used. A week that began later counts only for the hours it measured.
_Avoid_: observed week, real week

<a id="log-week"></a>**log week**:
A past week without measurement, rebuilt from session logs (`log_weeks`): activity times **k**, weighted with the tariff of the running week for the typical level and the blend and with that of its own hours in `estimated_weeks` (see **announced period**). At most `MAX_LOG_WEEKS` (8) count, each at half the weight of a measured week in the **rhythm** (`LOG_WEEK_WEIGHT`); the **typical level** and the **blend** count it like a measured week. Its end appears in `estimated_weeks`. A log week that reached the limit cannot be told apart from one that did not, so it is never a **stopped week**.
_Avoid_: estimated week (the list name only)

<a id="stopped-week"></a>**stopped week**:
A measured week that stood at 100 % from some hour to its end (`stop_idx`); after a reset in mid-week the last such stretch counts. What it would have used after the stop is unknown, so the typical level and the **blend** continue it from there like a forecast made at that hour. Its end in `past_weeks` stays the reported 100 %. In the figures measured at the normal rate, a week that goes beyond 100 % there also counts as stopped, and one that stopped at the reported 100 % can stand below 100.
_Avoid_: full week, capped week

<a id="announced-period"></a>**announced period**:
A span of full hours, announced by Anthropic, in which usage counts with a factor against normal (0.5: half). The **tariff** of an hour is the factor of the period that holds it, else 1; a finished **detected period** in which a percent brought more counts as such a period too, in the hours the list leaves to it. tokentempo ships the list and converts past weeks to the tariff of the running week; an **own entry** changes it; the setting `announced_periods` switches all of them off. A period that touches the running week is `upcoming`, `running` or `ended` (its **phase** in `metering`).
_Avoid_: promotion, discount window

<a id="own-entry"></a>**own entry**:
A period the user entered with `metering add` (`metering.json`). With an end it counts in its hours instead of the **announced period**s. Without one it is a **lasting change** (limit, plan) that multiplies the tariff from its start on. One that only ignores switches the report of **detected period**s off and leaves the tariff as it is.
_Avoid_: override, manual promotion

<a id="detected-period"></a>**detected period**:
A span of full hours, found in your own data, in which one percent of the week limit brought more or fewer tokens than in the rest of the last ten weeks. Its factor is the percent per token inside against outside (below 1: a percent brought more). It is `running` or finished. Unlike an **announced period** it states no cause. Once finished, one in which a percent brought more is converted like an announced period; a running or a dearer one never is.
_Avoid_: promotion, anomaly, discount

<a id="tokens-per-point"></a>**tokens per point**:
How many million weighted tokens of Claude Code one percentage point of the week limit brought: the sum of the tokens divided by the sum of the points over the same hours. Higher means more work for the same limit. Without the model weight of the search for detected periods.
_Avoid_: price per percent, exchange rate

<a id="k"></a>**k**:
The percent of the limit one unit of session-log activity costs at the normal rate, taken from measured hours of finished weeks (converted around an **announced period**). It turns log activity into percent for log weeks and for the typical level.
_Avoid_: calibration factor, scale

<a id="cold-start"></a>**cold start**:
The first rhythm and the **log weeks**, taken from the session logs because no measured history exists yet. They rest on the hourly values of the last 12 weeks, written from the **usage per hour** after every collection (`bootstrap` collects on demand); the first run reads the logs that still exist.
_Avoid_: bootstrap (the command name only), initial fill

<a id="confidence"></a>**confidence**:
How much evidence the learned rhythm rests on, from 0 to 1: `evidence / (evidence + CONFIDENCE_HALF)`, where evidence is the weighted number of weeks of data (the even-pace prior does not count). It is not a hit probability. It gates the budget decision and does not widen the **band**. Always 0 for the five-hour window.
_Avoid_: trust, certainty, probability

<a id="accuracy"></a>**accuracy**:
The mean absolute error, in points, of the blend made at mid-week, checked against the real ends of earlier measured weeks (`accuracy`). A week that ended at 100 % counts any forecast above 100 % as a hit, and a week already at 100 % at mid-week is not checked. It is measured at the normal rate of the **announced periods**, so a period does not move it. It is `null` until `MIN_BACKTEST_ERRORS` (3) weeks can be checked; the first two measured weeks are never checked, so this takes at least five. It gates **upgrade_allowed**.
_Avoid_: backtest error, hit rate

<a id="stage"></a>**stage**:
How well the week forecast is grounded (`stage`): 1 without learned data, 2 with learned weeks, 3 once **accuracy** exists.
_Avoid_: phase, maturity

<a id="benchmark"></a>**benchmark**:
The daily replay of every forecast rule on your own weeks, each case seeing only data up to its start (`benchmark`, `benchmark.json`, version `BENCH_VERSION`). It never changes the forecast rule; it supplies the measured error for the **band**, and reports a better beta only as a hint. It scores every week at the normal rate (see **announced period**). It is computed once a day and again when the announced periods in use change, and its file counts only for the periods it was computed with. The candidates are `blend`, `share`, `amount`, `linear`, `previous_end` and `mean_end`.
_Avoid_: bench, backtest, test bench

<a id="jump-share"></a>**jump share**:
The share of a week's usage that came in jumps of at least 2 points between two measurements of the same window (`jump_share`). An upper estimate of usage outside Claude Code, which the session logs do not see. Only hours at the normal rate count (see **announced period**).
_Avoid_: outside usage

## Budget for agents

<a id="budget"></a>**budget**:
The state agents read (`budget --json`, `budget.json`, MCP tool `budget_status`): per window used, forecast, factor, level, `hint`, confidence, accuracy and, for the week, `metering` (see **announced period**), the `tightest` window and the two flags below. Its `status` is `ok`, or `unknown` without a fresh observation (older than `stale_after_minutes`) or without a week window.
_Avoid_: situation, budget state

<a id="unknown"></a>**unknown**:
The budget `status` without a fresh observation or a week window. Then `decision_allowed` and `upgrade_allowed` are absent, and absent means: no decision from the budget.

<a id="decision-allowed"></a>**decision_allowed**:
True when the week is not `early` and its confidence reaches `agent_min_confidence` (0.5 by default). Only then may the budget influence a model choice or an agent start.

<a id="upgrade-allowed"></a>**upgrade_allowed**:
True when `decision_allowed` holds, the week level is `room`, and `accuracy` exists and is at most `agent_max_accuracy_error` (10 points by default). Only then may the budget be a reason for a stronger model.

<a id="hint"></a>**hint**:
The per-window flag that the forecast is at or above `HINT_PCT` (90 %), with a margin of `HINT_MARGIN` (2 points) before it clears again.

<a id="guard"></a>**guard**:
The PreToolUse hook on the `Agent` tool (`tokentempo guard`). At a subagent start it does nothing, adds a hint, or asks; it never forbids and lets the start through on any error. Its decisions are `none`, `hint`, `ask` and `ask_unattended` (a session without a dialog, such as `claude -p`, where asking would refuse the start, so the question is given as a hint). It asks when the **tight** window is at `ease` and either the requested model family is in `EXPENSIVE_FAMILIES` or at least `agent_parallel_threshold` agents already run, and always when a limit is reached. `guard-stats` counts what it did.
_Avoid_: brake, gate, watchdog

<a id="latitude"></a>**latitude**:
The range an agent task allows for a model or an effort: exactly two values, the cheaper first. The first is the default; the second may be taken only when `decision_allowed` and `upgrade_allowed` are true and the week level is `room`. The core does not compute or store it; the agent reading the budget applies it.
_Avoid_: range, option, fallback

## Costs

<a id="weighted-tokens"></a>**weighted tokens**:
The measure of cost in session logs: input, output and cache-creation tokens count in full, cache reads at `CACHE_READ_WEIGHT` (0.1). The raw sums per kind stay beside it (`raw`).
_Avoid_: token count, cost

<a id="model-family"></a>**model family**:
The kind of model behind a log entry: `opus`, `sonnet`, `haiku`, `fable`, `other` (an unknown id) or `unknown` (no model). In the guard it is the family a start asked for; in costs it is the family that ran.
_Avoid_: model, tier

<a id="role"></a>**role**:
What a subagent was for: its `agentType`, or `unknown` without one. Costs split every role by model family and count its agents.
_Avoid_: agent type, persona

<a id="feature"></a>**feature**:
A project and git branch pair in the cost report. Its `kind` is `feature`, or `no_feature` for `main`, `master` and `HEAD`, or `no_branch` without a branch.
_Avoid_: ticket, task

<a id="baseline"></a>**baseline**:
The split of weighted tokens over main session, subagents and model families over the last 14 days, recorded once before agent steering (`costs --baseline`, `baseline.json`) and compared later (`baseline_compare`, in points `diff_pp`).
_Avoid_: reference, benchmark (that is the forecast replay)

## Agent access

<a id="mcp-server"></a>**MCP server**:
`tokentempo mcp`, a read-only server with six tools that return the same JSON as the matching command: `budget_status`, `rhythm`, `costs`, `baseline_compare`, `reserve` and `guard_stats`. The skill `skills/tokentempo` tells an agent how to read them.
_Avoid_: API
