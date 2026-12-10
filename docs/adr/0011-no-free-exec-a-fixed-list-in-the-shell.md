# No free `exec`: the shell runs a fixed list of core calls

The interface calls named core calls only. The shell (the Tauri part of the [app](../../GLOSSARY.md#app)) checks each one against a fixed list (`ALLOWED` in `app/src-tauri/src/core.rs`) and starts the process without a shell, with a time limit and the whole process group ended on abort. A new call needs a new entry in the list, a test and an entry in [the CLI reference](../cli.md).

The earlier artifact was allowed to execute any shell command. With the list, a flaw in the interface cannot become arbitrary command execution; the list is a second safeguard at a low price.

## Considered Options

**A generic `exec` capability** that the interface fills with the command was rejected: it would give the interface the same power the artifact had, to run any command.

## Consequences

Every setting that the app can change (for example `config api_fallback on|off`) is one entry per value.
