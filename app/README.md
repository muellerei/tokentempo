# tokentempo Mac app

A Tauri shell (Tauri 2.13.0) around `ui/index.html`. The [core](../GLOSSARY.md#core) (`tokentempo`) stays installed
separately; the app only calls it through the command line (contract: `docs/cli.md`). It is the [app](../GLOSSARY.md#app)
of tokentempo and replaces the earlier Claude artifact.

## Requirements

- macOS 13 or newer (the login item needs `SMAppService`).
- The core is installed (`tokentempo setup`, or `install.sh` in the clone; see `docs/installation.md`). Without it the app shows sample data and the commands to install it.
- To build it yourself: Rust (`cargo`, `rustc`) and the Tauri command line: `cargo install tauri-cli`. Versions: `cargo tauri --version`,
  libraries in `src-tauri/Cargo.lock`. Not needed with Homebrew: the formula brings the app ready built, and `tokentempo setup` copies it to `~/Applications/TokenTempo.app`.

## Build and start

With Homebrew there is nothing to build: the release workflow builds the app universal and signs it ad hoc, and the formula installs it (`docs/installation.md`). The rest of this section is for building it from a clone.

    app/build.sh

Builds the app, quits a running instance and copies the app to `~/Applications/TokenTempo.app`.
A failed build leaves the installed bundle in place. If moving the staged bundle into place fails, the script restores the previous bundle. If that move also fails, it prints the path to the saved bundle. After an interrupted swap, `tokentempo setup` can recover the saved bundle from the same directory. After a successful install, start it with a double click
or `open ~/Applications/TokenTempo.app`. A change to `ui/index.html` takes effect after running `app/build.sh` again.

The build signs the app ad hoc with the bundle ID as identifier (`signingIdentity: "-"` in `tauri.conf.json`).
Without it every binary gets a new identifier derived from its hash, and the login item would point at a stale
identifier after the next build.

Tests:

    cd app/src-tauri && cargo test      # list of core calls, time limit, process group, permissions
    cd app/ui-tests && node --test      # adapter desktop.js against a fake shell, the page, texts and language

## Layout

- `ui/index.html`: the interface, no bundler, loaded by the shell as `frontendDist`
- `ui/desktop.js`: adapter that builds the `desktop` object from what the shell offers (the only file that knows `window.__TAURI__`); test: `ui-tests/desktop.test.mjs`
- `ui/texts.js`: dictionary of the app texts in German and English; the language comes from the core (`language` in `tokentempo json`), never from the browser; test: `ui-tests/language.test.mjs`
- `ui/weektext.js`: the sentence under the week bar as a pure function, word for word the same as in the core; test: `ui-tests/weektext.test.mjs`
- `ui-tests/pageharness.mjs`: runs the real page in a bare context with a fake `desktop` object, for the page tests (`sections.test.mjs`, `weekschart.test.mjs`, `clickable.test.mjs`)
- `src-tauri/src/core.rs`: the fixed list of core calls, no shell, with a time limit and process group (no Tauri, testable)
- `src-tauri/src/commands.rs`: thin Tauri commands; `lib.rs` assembles the app (plugins, menu, ticker, first start); `events.rs`: events from the shell to the page
- `src-tauri/src/tray.rs`, `window.rs`, `layout.rs`: menu bar item and the window under the icon; `icon.rs`: tray image from a PNG data URL; `menu.rs`: the tray menu as the page sends it; `appmenu.rs`: app menu; `system.rs`: Dock badge, the shortcut `⌥⇧T`; `notifications.rs`: permission and notifications through `UserNotifications` ([ADR 0027](../docs/adr/0027-notifications-go-straight-to-usernotifications.md))
- `src-tauri/src/windowstate.rs`: the remembered size and position of the window (no Tauri, testable)
- `src-tauri/src/ticker.rs`: refresh every 3 minutes, also while the window is hidden; `autostart.rs`: login item through `SMAppService` (first-start rule, switch `--unregister-login-item`)
- `src-tauri/tests/`: core call against a test program (`core_cli.rs`) and the app's permissions (`capabilities.rs`)
- Plugins: `global-shortcut`, `single-instance` (the login item goes directly through `objc2-service-management`, notifications through `objc2-user-notifications`); permissions in `src-tauri/capabilities/default.json`
- Window 480 × 820 at first, without a frame; it keeps the size you give it across hiding and restarts, and with "hide on blur" off also its position; `⌘W` hides it, a click on the Dock icon brings it back, `⌘Q` quits; a second start brings the running app's window to the front
- Login item: on at the first start (system login item "TokenTempo"). `tokentempo teardown` (`uninstall.sh`) asks the app to unregister it and warns if that fails. With `--purge` it removes the app too

## Notes

- Run only one interface at a time: do not run the earlier Claude artifact next to this app (duplicate menu bar items,
  notifications and queries). If it is still installed, uninstall it.
- Test only with the app in `~/Applications`, never from `/private/tmp`: there macOS rejects notifications without asking.
- `cargo tauri dev` shows no notifications: the system framework needs an app bundle, and without one the settings say that the state is not readable.
- The Dock badge needs the permission for notifications. If it is missing, allow them and switch on "Badge app icon" for TokenTempo in the macOS notification settings.
- To try another data copy: quit the app with `⌘Q`, then `open --env TOKENTEMPO_HOME=<folder> ~/Applications/TokenTempo.app`.
