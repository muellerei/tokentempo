# Setup is a command of the core, and the core runs from where it came from

`tokentempo setup` and `tokentempo teardown` are commands of the core, in `src/tokentempo/installer.py`. `install.sh` and `uninstall.sh` stay as thin shells: they find a Python and call the same commands. This replaces [ADR 0014](0014-setup-runs-in-the-terminal-not-from-the-app.md), which made the installer a script in the clone. Its reason still holds: setup runs in the terminal, never from the app.

A user who installed through Homebrew has no clone and no script. A script that lives in a clone cannot be the installer for them, and `brew upgrade` would leave the installed core behind unless someone ran it again.

The decision, in short:

- **The core is installed from an [origin](../../GLOSSARY.md#origin)**: the clone or Homebrew's `opt/tokentempo/libexec`. `setup` records it in `install.json`.
- **With Homebrew the wrapper starts the core straight from `opt/`**, so `brew upgrade` takes effect at the next call. **The copy in the data folder is the fallback**: when the Homebrew folder is gone (after `brew uninstall`), the wrapper starts the copy, and the statusline, the hook, the collector and the MCP entry keep working. The collector renews the copy while it runs from Homebrew, so the fallback does not go stale.
- **With the clone the wrapper always starts the copy.** The clone is never read at run time: it usually lies under `~/Documents`, which macOS closes to background processes, and a half-finished branch would otherwise go live at once. `install.sh` and `app/build.sh` refresh the copy.
- **The app stays a copy** in `~/Applications`. A bundle cannot be a link into `opt/`: the login item and Gatekeeper see the real path, which is gone after `brew upgrade`. `setup` renews it; `doctor` and the app say when it lags behind the core.
- **`setup` writes down what it wrote** (`wrote` in `install.json`), and `teardown` removes only that. An entry of the same kind that someone else wrote stays.

## Considered Options

**A: the formula calls the existing `install.sh`.** After `brew upgrade` the old core would stay active until someone ran the script again, and the app and the core would drift apart. Rejected.

**B: the wrapper points only at `opt/tokentempo/libexec`.** `brew upgrade` works at once, but after `brew uninstall` the statusline, the LaunchAgent and the MCP entry would call into nothing, and there would be no `teardown` any more, because the script needs files from the data folder. Rejected; the chosen option keeps its advantage and closes the gap with the copy.

**C: the active core is always the copy and renews itself.** The collector runs under launchd and would have had to copy from the clone under `~/Documents`, which macOS protects from background processes. `tokentempo` on the `PATH` and the copy would have been two different versions on the same data for up to 15 minutes. The renewal would have reacted only to a new version number, so a rebuilt formula without one would never arrive. It also needed version folders, a link, a marker file, a lock and a version comparison. Rejected.

**Homebrew's `post_install` doing the setup.** Not possible: Homebrew runs it in a sandbox that may write only into its own prefix, so the formula can write neither `~/Library` nor `~/.claude`. The user runs `setup` once.

## Consequences

- Installing, updating and removing are one code path for the clone and for Homebrew, tested in `tests/test_installer.py` with fake folders and a fake `launchctl`.
- The MCP server, the guard hook and the skill link are switches of `setup` (`--mcp`, `--guard`, `--skill-link`), off by default: the MCP server hands every connected agent the project paths of the user's projects ([privacy](../privacy.md)).
- `setup` trusts an origin and a Python only if they belong to the user or to root and nobody else can write them. The check runs at `setup`, not at every start of the wrapper: a check at run time would cost time in every statusline call and would not protect against an account in the `admin` group, which Homebrew itself trusts.
- `teardown` runs from the copy, so it also works after `brew uninstall`. Messages that advise it then name the full path of the wrapper.
- Switching the origin (clone to Homebrew or back) happens only through `setup --origin` or `install.sh`, and `setup` says so with an `origin changed` line.
