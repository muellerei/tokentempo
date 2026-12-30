# The history heals from an hourly copy

After each run that read the session logs, `history.sqlite3` is copied to `history-copy.sqlite3`. `collect` and `bootstrap` restore it from there when it is damaged, missing, empty or has never finished a collection; a damaged file is set aside as `history-damaged.sqlite3` first, also a damaged copy beside a history that is gone.

The measured percentages stand nowhere else. The session logs give back the usage per hour as far as they are still there, never the percentages.

The file is restored in place, with SQLite's backup and under its locks, while other processes keep writing. Only a file so broken that SQLite cannot write into it, and so no other process can either, is swapped for a finished one. It is set aside by copying: moved away, the statusline would start a new file in the gap, and its journal would later belong to the wrong one.

## Measured

Files damaged by random bytes, by cutting them in half, by broken pages and by a broken first page, an empty file and a missing one, under Python 3.9 and 3.11: 180 restores with three processes writing at the same time, and 180 more in which the restore was killed at a random moment in 141 cases and then run again. Every file was whole afterwards and had all measured percentages of the copy.

## Considered Options

**Only keeping the display alive** leaves every later write failing until someone replaces the file by hand.

**A daily copy** loses up to a day of percentages instead of at most about an hour.

**A second file for the measured values** splits one history into two that have to agree, and both can break.

**Moving the broken file away** opens the gap described above.

## Consequences

The data folder holds the history about twice, three times after a damage, names included: `collect --forget-names` has to clean the copy and delete the file set aside, except after a restart without a usable copy: that file is then the only source of the earlier percentages, and the command says so. Whoever deletes the history by hand also deletes the copy. As long as a restore is due, nothing is collected, or the empty collection would replace the copy.
