# No migration code in the repository

After the renames before publication the repository knows only the new names. The one existing installation was switched once, by hand, with a throwaway script outside the repository.

There is exactly one machine with old data, and migration code in a public repository serves nobody else.

The one-time steps were: uninstall without `--purge` (it unregisters the login item and removes launchd entry, statusline entry, `app/` and `bin/`), swap the key `lage` to `level` in every line of `guard-log.jsonl` (with a backup, proven on a copy first, other lines unchanged), rename `pruefstand.json` to `benchmark.json`, delete `costs-cache.json`, install again, then check `doctor --json`. The old app folders are named and removed only when the owner says so.

## Considered Options

**A migration in the installer or at the start of the app** was rejected, see above. Its earlier form, moving an old login item plist at the start of the app, was removed for the same reason.

**Leaving the old data** (a guard log with `lage`) was rejected: old lines would count as `missing` in the retrospective of the guard.

## Consequences

Display settings and the window position of the app are lost, and the marker of the first start is missing, so the app switches the login item on at the first start. Both were accepted for one user.
