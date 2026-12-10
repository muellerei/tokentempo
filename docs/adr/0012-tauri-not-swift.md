# The shell of the Mac app is Tauri, not Swift

The Mac app is a Tauri 2 shell around a web interface (`app/ui/index.html`). The Swift alternative was not built.

Decided on 2026-12-02 after a trial before building: all nine checkpoints held with Tauri 2.13.0. Tauri also keeps Windows and Linux open, while Swift would tie the app to macOS.

The interface is plain HTML and JavaScript, so the same interface runs in the shell without a rewrite. The earlier artifact phase had run the interface in the Claude desktop app; it was replaced by the own app.

## Considered Options

**A native Swift app** was rejected: the trial showed Tauri meets all checkpoints, and Swift would close the way to other platforms.

**The Claude artifact** (the interface inside the Claude desktop app) was replaced: changes ran through a prompt and a restart, and guard and costs were missing.

**SwiftBar** as a second menu bar display next to the app was dropped later, see [ADR 0022](0022-the-swiftbar-plugin-was-removed.md).

## Consequences

The app is built locally with Rust and the Tauri command line tool (`app/build.sh`); the build is documented in [the installation guide](../installation.md). Notifications from the app work only when it runs from the user's `Applications` folder: macOS refuses them from another location without asking (measured with Tauri and with a Swift counter-check alike).
