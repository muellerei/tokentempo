# The login item uses `SMAppService`, not a LaunchAgent plugin

The app registers itself as a login item through `SMAppService` (macOS 13 and newer), implemented in `app/src-tauri/src/autostart.rs`. This replaces the earlier use of the Tauri autostart plugin (decided 2026-12-02: login item through the plugin, on at the first start, marked by `first-run-done`). The state of the login item comes from the system; an emptied storage of the interface does not switch the login back on.

Decided on 2026-12-07 after System Settings showed the LaunchAgent as "tokentempo-app" with an executable icon. A bundle id in the plist did not help without a team id, and AppleScript would have needed an automation dialog. The entry now carries the name of the app and its icon.

`SMAppService` cannot be unregistered from the shell, so the app has a switch (`--unregister-login-item`) that unregisters the login item and exits; `uninstall.sh` uses it.

## Considered Options

**The LaunchAgent variant of the Tauri autostart plugin** was replaced: wrong name and icon in System Settings, and a bundle id in the plist is without effect when there is no team id.

**The AppleScript variant of the plugin** was rejected: it would have needed an automation dialog.

## Consequences

The app needs `unsafe` calls into the system framework (`objc2-service-management`). The login item hangs on the bundle identifier, so a change of that identifier registers it anew, see [ADR 0018](0018-identifiers-follow-the-github-account.md). That the entry stays active across builds depends on the fixed signing identifier in [ADR 0016](0016-ad-hoc-signature-with-a-fixed-identifier.md).
