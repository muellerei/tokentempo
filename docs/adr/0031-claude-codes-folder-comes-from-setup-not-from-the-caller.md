# Claude Code's folder comes from `setup`, not from the caller

`setup` notes the `CLAUDE_CONFIG_DIR` it runs with in `install.json`. Every reader of the session logs takes that folder, whatever variable its own process has, next to the default folders `~/.claude` and `~/.config/claude`. The variable of the caller only counts while nothing is noted. The guard is the exception: it reads the role files of the session it runs in.

Before, the result of collecting depended on who started it. The app, launchd and other terminals see the variable not at all or with another value. A run that did not find the logs still moved the mark of the last success on, so the next one started after it and the hours were lost.

Two things go with it. `history.sqlite3` keeps the folders the last successful run read, and a folder that is not among them has everything read again. And while the noted folder cannot be listed, nothing is read or written.

## Measured

A replay of ten hours of usage, one response per hour; the figure is what ends up in the usage per hour.

| Case | before | folder only noted | noted, folders read and waiting |
|---|---|---|---|
| App without the variable between two runs of the collector | 5 of 10 | 10 | 10 |
| Folder temporarily out of reach | 5 | 10 | 10 |
| Collector runs before `setup` knows the folder (upgrade through Homebrew) | 3 | 3 | 10 |
| Terminal with the folder of another account | 8, and 4 of the other | 10, and 2 of the other | 10, none of the other |

## Considered Options

**Only the app handing the folder on** leaves launchd and other terminals as they were.

**Adding folders to the list of those read, never removing one,** treats a folder that was missing in a run that moved the mark on as known, so what it holds from that time is never read.

**Keeping only the mark of the last success, without the folders,** cannot tell that a folder was added: the collector that ran before `setup` noted it has lost those hours.

**The variable in the plist of the collector** reaches the collector only, and the value would sit in two places.

**Reading the other folders while the noted one is out of reach** counts too few tokens against the same percent, which distorts what a percent brought and the search for detected periods.

## Consequences

`costs` in a terminal with another variable shows the folder of `setup`; to change it, run `setup` with the variable set. A folder that is gone for good stops the collecting until then, and `doctor` says so. The first run after an update reads all logs once.
