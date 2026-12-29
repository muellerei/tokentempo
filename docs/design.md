# Design

## Principles

- **Never color alone.** Every state has a symbol and a word (red-green color blindness). Colors (blue, orange) are only an addition; "ease off" also has a dashed border, "too early" a dotted one.
- **Quiet in the normal case.** It becomes conspicuous only when action is needed (the "only when action is needed" options for the menu bar and the Dock).
- **Rhythm instead of the clock.** The fair-pace mark follows the learned weekly rhythm, so that nights and weekends do not count as "too slow".
- **Honest about uncertainty.** The display says in one sentence where you will probably land and how high it may go if the week runs high, and shows an uncertainty band that gets more accurate with every measured day. Estimated values are marked; the app shows neither confidence percentages nor hit counts.

## Pace bar (three values in one)

| Part | Rendering |
|---|---|
| Used | filled bar |
| Fair pace to 100 % | vertical mark with a triangle |
| Forecast at the reset | hatched extension, a stroke at the end above 100 % |

Below it a legend with the values and a sentence about the fair-pace mark.

## Arrows

`↗ → ↘ ■ …` in the text variant (U+FE0E), so that macOS does not turn them into emoji. The same characters in the menu bar, the Dock badge, the badge in the app and the notifications.

## Curves

- Used: thick, solid. Estimated before the measurement began: thin, semi-transparent.
- Fair pace (rhythm): dotted.
- Forecast: dashed, with a gray band.
- Earlier weeks: measured filled gray, estimated hatched with "~", this week dashed, with its sentence only when the bar is there; in the early phase there is no bar, but "forecast follows". When the forecast converted past weeks to the running week's rate, a sentence below the chart says so: the bars keep what counted at the time, so they do not match the usual value shown above, and the sentence explains the gap. It gives no cause, and the app names no announced period anywhere: a percent can buy more for other reasons too (another plan, other models, less work on claude.ai), and the page shows what the measurements show. Your own entries are not such a cause: each is named under the week bar and marked "your entry", as long as the core reports it. More than three fold behind a button, so the limit is visible and nothing is dropped silently.

## What a percent buys

A detected change shows as a badge next to the stage, in the same form, and as a sentence that says about when and in which direction, never why; the section names possible reasons as possibilities. In the charts, color is never alone: a changed bar carries ▲ or ▼, a legend names both, and the hint of every bar says it in words. The section starts closed, so that the page stays short.

Points per project are estimates and always look like one: "~" before a whole number, "<1" below half a point (rounding would claim "none" or a full point), "–" without a value. The sentence under the costs says what the estimate leaves out.

## Language

Interface in German and English (the language comes from the core, which follows the system language, and the Mac app uses the same one). Code and comments in English.
