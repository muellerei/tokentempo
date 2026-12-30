# Features

Everything in this document is shown by the Mac app (`app/`). It reads only what `tokentempo json` delivers.

## Window and refresh

- **Window:** 480 × 820 at first, at least 380 wide and 360 high, without a system frame. It can be dragged by the top strip. The size and the place you give it are kept across hiding and restarts, whatever the setting "Hide the window on a click elsewhere or Esc" says (it only decides whether the window hides), and the size is limited to the usable area of the screen it opens on. A click on the symbol shows or hides the window without moving it. Without a remembered place (as long as you have not moved it) it appears under the menu bar symbol, also right at the start: the app sets up the symbol before it first shows the window and waits up to one second for the system to place it. If the screen it was on is gone (unplugged, other layout), it appears under the symbol instead, and the place comes back when the screen does; a window that hangs over a screen edge or the Dock stays where you put it, as long as its top strip can still be grabbed (if not, it is pushed back onto the screen, or opens under the symbol when less than half of it lies there). The window starts hidden and appears once its size is set, so it does not jump. If the file with the size is missing or damaged, the app uses 480 × 820 again. `⌘W` and
  closing hide it and the app keeps running; a click on the Dock icon brings it back, `⌘Q` quits the app.
- **Refresh:** every 3 minutes, also while the window is hidden (the shell sets the beat). Every refresh reads the numbers first (`json --no-costs`) and shows them at once; the menu bar item, the badge and the notifications follow from that read. The costs are shown only with "Show costs" in the settings of the app (default off). Because calculating them is the slow part and only the window shows them, they are read after the numbers with `json`, only while the window is visible, and nothing waits for that read: further refreshes and the switches go on meanwhile, and only one such read runs at a time. Showing the window, whichever way (menu bar click, shortcut, menu, Dock), starts one; until it answers the window shows the costs of the last read. In addition the
  "Refresh" button in the footer and "TokenTempo > Refresh now" in the app menu; both ask the core with `collect --force`. Until the new numbers are there the button is locked and reads "Refreshing …", and neither of the two starts a second run.
- **When a read fails:** the window keeps the last real values and shows a banner "As of 14:05, current values could not be read: …" with the error. If the very first read fails, the window shows only the error, no number. Sample data appear only without a core. The menu bar item and the Dock badge are set again from the last values after a failed read.
- **Without a core:** sample data and the terminal command for the installer, without a button to set anything up.
- **Language:** The app shows all texts in German or English, the language the core names (setting `language`: automatic follows the system, English if that is neither). The switch is in the settings; the statusline and the command line follow it.
- **Sections:** the settings have two checkboxes, "Show guard" and "Show costs" (in the order of the sections), both off by default. They decide whether the guard and costs sections appear in the window; a change redraws the window at once. While the costs are read for the first time, the dialog says so right under "Show costs" from the moment it is switched on, and after a failed read it shows the error there; the costs section says the same.
- **Single instance:** A second start does not open a second window but brings the window of the running app to the front.
- **Login:** The app starts by itself after login (setting "Launch at login", on at the first start).
  The state comes from the system, not from the app.

## Menu bar

- **Symbol:** a mini bar, filled up to the current usage, with a stroke at the fair-pace mark. It changes with the data (template image, macOS tints it to match the menu bar).
- **Text next to it** (configurable): direction arrow, usage, forecast at the reset, 5-hour value. Example: `→ 44 % ▸ 96 %`.
- **Age mark:** once the values are older than the core names (`snapshot.age_shown_after`, twice `stale_after_minutes`, 60 minutes by default; the statusline appends the age from the same moment), the text carries a `~` in front (`~→ 44 % ▸ 96 %`) and the tooltip says "As of 14:05". The age counts on the clock of the app, so it keeps growing while reads fail.
- **Only when action is needed** (option): values appear only at "↘ ease off" or "■ limit reached", otherwise just the mini bar.
- **Click (default, like a popover):** shows the window where it was left, or below the item without a remembered place (top right if a menu bar manager hides the item); a second click hides it again, and so does a click elsewhere or Esc while "Hide the window on a click elsewhere or Esc" is on. Can be switched off in the settings; then the window stays open on a click elsewhere and on Esc.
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

Sections 11 (guard) and 12 (costs) are delivered by `tokentempo json` as the fields `guard_stats` and `costs`; the app draws them from those. Both sections are hidden by default: the checkboxes "Show guard" and "Show costs" in the settings of the app show them, at once. The choice is stored in the app (see [settings](settings.md)), not in the core. The sample data without a core show both.

1. **Header:** reset time, time remaining, elapsed share of the window, plan (from the Claude Code credentials).
2. **Direction:** badge with arrow and word, plus the [factor](../GLOSSARY.md#factor) (e.g. `×1.06`) and an explanatory sentence. While a [detected period](forecast.md#detected-periods) runs, a second badge says "1 % goes further" or "1 % goes less far" (`week.percent_change`); it is not a button.
3. **Pace bar:** usage (filled), fair pace to 100 % (mark), forecast at the reset (hatched), below it the explanation of the fair-pace mark. For a detected period that runs or ended in this week, a sentence under the week bar says since when, or from when to when, a percent brought much more or much less than usual. It names no cause. Below it, each [own entry](cli.md#metering-own-entries) has a sentence of its own, in the order they start: how much usage counts, since or from when without an end, from when to when with one. With more than three, the button "Show more (N)" opens the rest; entries that ended are the first to be folded away.
4. **Forecast sentence:** one sentence on where you will probably land at the reset and how high it may go if the week runs high ("Likely 80 % at the reset, about 95 % if the week runs high."). Too early in the week the note about that, at the limit it is omitted. An [announced period](../GLOSSARY.md#announced-period) is not named here: the forecast uses it, the app shows what the measurements show. `json`, `budget --json` and the MCP tool name it in `metering`.
5. **Course this week:** usage curve, fair-pace curve following your rhythm, forecast with the uncertainty band. Hours estimated before the measurement began are drawn thinner and lighter.
6. **Tiles:** daily budget until the reset, reserve at the reset (or expected limit time), pace of the last 24 h, usual value at this time of the week. The pace tile compares with your week average at the [normal rate](forecast.md#figures-in-the-normal-tariff) (`week.pace_ratio`), so the end of an announced period does not read as "faster"; without a comparison from the core there is none, and with an older core without the field the app compares the two paces itself. The usual value can be above 100 %.
7. **5-hour window:** only if the data contains it (not usually with Ultra).
8. **Earlier weeks:** final values; estimated weeks hatched with "~". The dashed bar for this week is missing in the early phase; the note below then says "forecast follows". If weeks were converted for the forecast so that they compare with this week, a second note says how many; the bars show what counted at the time.
9. **What one percent buys** (below the earlier weeks, once two weeks have a value; from `week.tokens_per_point`): how many million weighted tokens one percent of the week limit brought. The heading folds the section; closed, one line names the value of this week and the usual one. It is closed until you open it, the choice is stored in the app, and it never opens by itself. Open: the two values (or "not enough usage this week yet"), the sentence of a detected change with possible reasons (while one with less per percent runs, also a line that `tokentempo metering add` converts earlier weeks after a change of plan), one bar per week (a week a change touches has one per part) with a line at the usual value, a note on what counts, and the course over 48 hours each, from the first value on and at most eight weeks back, with the usual spread and a line where the change began. A bar with a change is blue (more) or orange (less) and carries ▲ or ▼; its hint names the value, points, tokens, the share of Opus and the direction.
10. **Your rhythm:** heat map weekday × hour. The note below names the period it rests on: "Average week from N days of measurement" for your own measurements, "Sum of N days of Claude Code history, preliminary until about <date>" while the estimate from the history is still used. The date is today plus the days missing to 14 days of own measurement ("about", because days without usage do not count). A frame marks the current hour (local time); hovering a cell shows weekday, hours and the value as a percentage of the strongest cell.
11. **Guard:** how often the guard did nothing, gave a hint or asked at subagent starts since the start of the subscription [week](../GLOSSARY.md#week) (without a week, in the last 7 days), by decision and by requested family; the heading names the period ("since Mon 10:00" or "last 7 days"); without starts a short note. Only with "Show guard" in the settings of the app, otherwise the section is absent; the checkbox does not depend on the guard hook, without the hook the section shows its short note. A switch "This week | Last week" above the first visible of the guard and costs sections changes both at once, with no new call to the core; last week is the 7 days before the start of this week, and its headings name the real times ("last week (Mon 10:00 to Mon 10:00)"). The switch is not stored, so the app starts on "This week". It is absent when no section is shown, without a known week (the sections then show the last 7 days), with a core that does not report last week yet, and while one of the shown sections has no last week; the page then shows this week.
12. **Costs** (only with "Show costs" in the settings of the app, otherwise the section is absent): weighted tokens since the start of the subscription [week](../GLOSSARY.md#week) (without a week, the last 7 days; the heading names the period, "since Mon 10:00" or "last 7 days"): model mix (share per model family, main session and subagents separately; the families stand in the fixed order fable, opus, sonnet, haiku, then any other names alphabetically, with other and unknown last), then per project (last folder name; "unnamed" for hours stored without a name) the weighted tokens and the estimated points of the weekly limit ("~12", "<1" below half a point, "–" while the week has fewer than 10 measured points), then the largest items per feature (project folder and branch, only the last folder name) and per role, 5 rows each; a button "Show more (N)" opens the list up to 50 rows, with a last row "N more, together X" for what is left out ("More, together X" in the project list, which gets no count), and "Show less" folds it again (each list on its own; the state lives in the page until the app is restarted, it survives the refresh and the switch to last week); without costs a short note. While the costs are read for the first time the section says so. If reading them fails, the section says that too, with the error; costs read earlier stay, with the time they were read, and the next refresh tries again. Two short sentences below say what "weighted" means (cache reads count 0.1, everything else counts as tokens) and that the costs count only Claude Code, while the weekly percentage also includes claude.ai and the desktop app, so the two numbers cannot be converted into each other. While the project list shows, the second sentence says instead that the points per project are estimated: usage on claude.ai and in the desktop app is spread over all projects, and projects with much Opus tend to come out too low. Apart from the project list, which comes from the [usage per hour](cli.md#field-costs-in-json), the data comes from the same evaluation as `tokentempo costs --json`. The switch above the guard section (or above this one if the guard is off) shows last week's costs with the same layout. `json` reads the histories once for both weeks (measured over five runs: cold 3.6 to 6.9 s, median 4.3 s; warm 0.08 s), so this week's result is valid for 15 minutes from `costs-cache.json`; within that time further calls cost nothing extra, and this week's costs lag by up to 15 minutes. Last week is final and stays in the cache until a new week begins or the log folders change.
13. **Footer:** source and age of the data, time of the last query, "Refresh".

## Dock

- Own icon (bar with arrow); the app also appears in `⌘Tab`.
- **Badge** (configurable): off, only when action is needed, arrow only (default), arrow and percent. Color (red) and position are set by macOS. It needs the same permission as the [notifications](#notifications): it does not show before you allow them. "Badge app icon" must also be on under System Settings > Notifications > TokenTempo.

## Notifications

Only on a change to "↘ ease off" or "■ limit reached", not on every update. They come as a banner without a sound, also while the app is in front. A click brings the window to the front, also when it was hidden. Older warnings stay in Notification Center until you clear them. macOS shows them only for the app in `~/Applications`.

- **Permission:** at every start the app asks macOS to allow notifications and the Dock badge. Once you have allowed or refused them, macOS does not ask again.
- **Hint in the settings:** while macOS reports no permission, the settings have a section "Notifications" that says so and where to switch them on. macOS reports the same while its question is still unanswered. If the state cannot be read, the section says that instead. With the permission given there is no section.

## Keyboard shortcuts

- `⌥⇧T` brings the window to the front (global).
- `⌘,` opens the settings, as does "TokenTempo > Settings …" in the app menu.
- `⌘W` hides the window, `⌘Q` quits the app, `Esc` hides the window (can be switched off, see Menu bar).

## Deliberately left out

- No to-do suggestions, no analysis of projects or contents.
- No color as the only signal.
