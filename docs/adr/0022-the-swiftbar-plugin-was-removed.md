# The SwiftBar plugin and the static detail page were removed

tokentempo no longer ships a SwiftBar plugin (`tokentempo menu`) or the static detail page (`tokentempo detail`, `detail.html`). Decided on 2026-12-10, before the first release, so nothing public breaks. The Mac app is the one display next to the statusline.

Three reasons:

- Since the Mac app, the guard, the costs, the heat map and the note on the plan stage existed twice, once in Python (`render.py`) and once in JavaScript (`app/ui/index.html`). A view that exists twice can disagree with its source, and every change had to be made in both places.
- A running plugin adds a second menu bar item next to the one of the app.
- Before the first release the plugin had no users. After the release, removing it would have been a breaking change.

## Considered Options

**Keeping the plugin and merging the duplicate** (the app and the page drawing from one shared source) was rejected: it would have kept a second display and a build step for the page, for a display nobody used.

**Leaving it as it was** was rejected: the duplicate stays a place where the two views drift apart, and the second menu bar item stays.

## Consequences

Without Rust there is no display in the menu bar: the app has to be built locally with Rust until there is a Homebrew formula. With the formula the app comes prebuilt and needs no Rust on the user's machine ([ADR 0024](0024-the-formula-ships-the-app-prebuilt.md)). Whoever does not want that still has the statusline, the command line and the MCP server.

The setting `bar_mode` now only shapes the statusline (`compact` or `full`). The value `quiet` only ever acted in the plugin and is gone; a saved `quiet` counts as `compact`, like any other invalid value ([ADR 0019](0019-no-migration-code-in-the-repository.md): no migration code). The installer has no `--no-swiftbar` option any more and no code that cleans up an old plugin or an old `detail.html`.

The cost report and its cache stay: they are the field `costs` of `json`, which the app reads.
