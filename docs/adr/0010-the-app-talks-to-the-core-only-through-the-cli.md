# The app talks to the core only through the command line, and the core stays Python

The Mac app calls the [core](../../GLOSSARY.md#core) only through the command line (`json`, `collect --force`, `config`). The contract is the output of these commands, documented in [the CLI reference](../cli.md). The core stays Python for now; a Rust port would be a decision of its own.

The app stays unchanged as long as a new core fulfils the same contract. Nothing in the app computes a number, and the same core serves the statusline, the MCP server, the guard and the app.

The decision to build an own Mac app in the repository came from the previous situation: the interface lived as an HTML artifact in a Claude account, every change ran through a prompt and a restart of the desktop app, and guard and costs were missing there.

## Considered Options

**Porting the core to Rust together with the app** was rejected for now: it is a piece of work of its own, and the command line contract makes it possible later without touching the app.

## Consequences

Every call costs a process start, so the app refreshes on a timer and the core caches expensive parts ([architecture](../architecture.md)). The Mac app needs the core installed separately; without it the app shows sample data and the terminal command for the installer ([ADR 0014](0014-setup-runs-in-the-terminal-not-from-the-app.md)).
