# Features

Everything in this document is shown by the Mac app (`app/`). It reads only what `tokentempo json` delivers.

## Window and refresh

- **Window:** 480 × 820, at least 380 wide, without a system frame. It can be dragged by the top strip. `⌘W` and
  closing hide it and the app keeps running; a click on the Dock icon brings it back, `⌘Q` quits the app.
- **Refresh:** every 3 minutes, also while the window is hidden (the shell sets the beat). Without the setting `app_costs` (default) `json` never calculates the costs. With it, a hidden window reads `json --no-costs`, because only the window shows the costs and calculating them is the slow part; the menu bar item, the badge and the notifications follow as usual. Showing the window, whichever way (menu bar click, shortcut, menu, Dock), reads `json` once, so the costs are fresh when it opens; until then the window shows the costs of the last read. In addition the
  "Refresh" button in the footer and "TokenTempo > Refresh now" in the app menu; both ask the core with `collect --force`.
- **When a read fails:** the window keeps the last real values and shows a banner "As of 14:05, current values could not be read: …" with the error. If the very first read fails, the window shows only the error, no number. Sample data appear only without a core. The menu bar item and the Dock badge are set again from the last values after a failed read.
- **Without a core:** sample data and the terminal command for the installer, without a button to set anything up.
- **Language:** The app shows all texts in German or English, the language the core names (setting `language`: automatic follows the system, English if that is neither). The switch is in the settings; the statusline and the command line follow it.
- **Single instance:** A second start does not open a second window but brings the window of the running app to the front.
- **Login:** The app starts by itself after login (setting "Launch at login", on at the first start).
  The state comes from the system, not from the app.

## Menu bar

- **Symbol:** a mini bar, filled up to the current usage, with a stroke at the fair-pace mark. It changes with the data (template image, macOS tints it to match the menu bar).
- **Text next to it** (configurable): direction arrow, usage, forecast at the reset, 5-hour value. Example: `→ 44 % ▸ 96 %`.
- **Age mark:** once the values are older than the core names (`snapshot.age_shown_after`, twice `stale_after_minutes`, 60 minutes by default; the statusline appends the age from the same moment), the text carries a `~` in front (`~→ 44 % ▸ 96 %`) and the tooltip says "As of 14:05". The age counts on the clock of the app, so it keeps growing while reads fail.
- **Only when action is needed** (option): values appear only at "↘ ease off" or "■ limit reached", otherwise just the mini bar.
- **Click (default, like a popover):** shows the window below the item (top right if a menu bar manager hides the item); a second click, a click elsewhere or Esc hides it again. Can be switched off in the settings.
- **Alternatively a menu** (setting "Open menu"): state in words, usage and fair pace, forecast, "Open details", "Refresh now", "Settings …". macOS allows only one of the two: click action or menu.

Note: The item lives only while the app is running. Menu bar managers (Ice, Bartender, Hidden Bar) can hide it, see [installation.md](installation.md#troubleshooting).

## Warning in the Claude Code statusline

When things get tight, the statusline appends a segment, to the output of the chained script, otherwise to its own
display. As long as nothing is tight, the line stays unchanged. At most one segment, in this order:

| Situation | Segment |
|---|---|
| a window at the limit | `■ Limit` (red, bold) |
| tightest window tight (factor below 1), guard on | `▲ tight, brake on` (red) |
| tightest window tight, guard off | `↘ tight` (yellow) |
| situation unknown for over 60 minutes, guard on | `? Budget` (gray) |

Behind both "tight" segments comes the expected [limit time](../GLOSSARY.md#limit-time) of the tightest window in local time, today only the time
(`Limit ~14:00`), otherwise with the weekday (`Limit ~Thu 14:00`); without `limit_at` or with a time in the past
the segment stands alone. The budget comes from `budget.json`, so it is the same one agents follow. The text carries the meaning
even without color. Switch off with `tokentempo config statusline_warning false`. Without a segment this costs no
measurable time, with a segment about 5 ms (determining the language); the time comes from `budget.json` and costs under 0.1 ms.

## Detail view (app window)

Sections 10 (guard) and 11 (costs) are delivered by `tokentempo json` as the fields `guard_stats` and `costs`; the app draws them from those. The costs section is hidden by default: it appears only after `tokentempo config app_costs true`.

1. **Header:** reset time, time remaining, elapsed share of the window, plan (from the Claude Code credentials).
2. **Direction:** badge with arrow and word, plus the [factor](../GLOSSARY.md#factor) (e.g. `×1.06`) and an explanatory sentence.
3. **Pace bar:** usage (filled), fair pace to 100 % (mark), forecast at the reset (hatched), below it the explanation of the fair-pace mark.
4. **Forecast sentence:** one sentence on where you will probably land at the reset and where in the worst case ("Likely 80 % at the reset, 95 % in the worst case."). Too early in the week the note about that, at the limit it is omitted.
5. **Course this week:** usage curve, fair-pace curve following your rhythm, forecast with the uncertainty band. Hours estimated before the measurement began are drawn thinner and lighter.
6. **Tiles:** daily budget until the reset, reserve at the reset (or expected limit time), pace of the last 24 h, usual value at this time of the week.
7. **5-hour window:** only if the data contains it (not usually with Ultra).
8. **Earlier weeks:** final values; estimated weeks hatched with "~". The dashed bar for this week is missing in the early phase; the note below then says "forecast follows".
9. **Your rhythm:** heat map weekday × hour. The note below names the period it rests on: "Average week from N days of measurement" for your own measurements, "Sum of N days of Claude Code history, preliminary until about <date>" while the estimate from the history is still used. The date is today plus the days missing to 14 days of own measurement ("about", because days without usage do not count). A frame marks the current hour (local time); hovering a cell shows weekday, hours and the value as a percentage of the strongest cell.
10. **Guard:** how often the guard did nothing, gave a hint or asked at subagent starts in the last 7 days, by decision and by requested family; without starts a short note.
11. **Costs** (only with `tokentempo config app_costs true`, otherwise the section is absent): the last 7 days in weighted tokens: model mix (share per model family, main session and subagents separately), the 5 largest items per feature (project folder and branch, only the last folder name) and per role; without costs a short note. The data comes from the same evaluation as `tokentempo costs --json`. Reading the histories takes a few seconds (measured cold 3 to 6 s per call), so the result is valid for 15 minutes from `costs-cache.json`; within that time further calls cost nothing extra, and the costs then lag by up to 15 minutes.
12. **Footer:** source and age of the data, time of the last query, "Refresh".

## Dock

- Own icon (bar with arrow); the app also appears in `⌘Tab`.
- **Badge** (configurable): off, only when action is needed, arrow only (default), arrow and percent. Color (red) and position are set by macOS. It appears only if "Badge app icon" is on under System Settings > Notifications > TokenTempo.

## Notifications

Only on a change to "↘ ease off" or "■ limit reached", not on every update. macOS shows them only for the app in `~/Applications`.

## Keyboard shortcuts

- `⌥⇧T` brings the window to the front (global).
- `⌘,` opens the settings, as does "TokenTempo > Settings …" in the app menu.
- `⌘W` hides the window, `⌘Q` quits the app, `Esc` hides the window (can be switched off, see Menu bar).

## Deliberately left out

- No to-do suggestions, no analysis of projects or contents.
- No color as the only signal.
