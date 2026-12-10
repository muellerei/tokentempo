# Setup runs in the terminal, not from the app

The installer is a script that the user runs in the terminal in the cloned folder (`install.sh`). The app sets nothing up; when the core is missing it shows sample data and the terminal command.

macOS protects the Documents folder. An app with a new signature on every build would ask for access again each time it touched a repository there. Running the installer in the terminal avoids that.

## Considered Options

**An installer inside the app** was rejected for the reason above.

## Consequences

The first run needs a terminal.

The installer later moved into the core as `tokentempo setup`; the scripts became thin shells around it. The decision to run setup in the terminal stands. See [ADR 0023](0023-setup-is-a-command-of-the-core.md).
