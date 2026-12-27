# Notifications go straight to UserNotifications, without the Tauri plugin

The app sends its notifications through Apple's `UserNotifications` framework (binding `objc2-user-notifications`), in one module, `app/src-tauri/src/notifications.rs`. `tauri-plugin-notification` is gone, and with it `notify-rust` and `mac-notification-sys`. The app asks for the permission at every start, shows banners also while it is in front, and says in its settings when macOS reports no permission.

Decided on 2026-12-27. The plugin injects a script into every page that replaces `window.Notification` and calls a command the interface has no right to call, so the developer console showed an error. The interface never used that script. The more important reason: on macOS the plugin sends through `NSUserNotification`, which Apple has deprecated. That interface has no permission request, and the plugin drops the result of sending, so the app never learned that a warning did not arrive.

The app asks without reading the state first and does not store the answer. The state is read from the system when the settings open. It sends without looking at the permission first. Every warning carries its own identifier, so an older warning stays in Notification Center next to the new one.

## What was measured

On macOS 15.7.3, with throwaway apps in `~/Applications`, each with a fresh identifier, signed ad hoc like the app and started through Launch Services:

- macOS shows the permission question to an ad hoc signed app.
- A click on the question itself, instead of "Options > Allow", opens System Settings, and the app gets a refusal at once. Allowing it there afterwards counts.
- While the question is open, macOS already reports the state as denied. The app cannot tell "not answered yet" from "refused", so the text in the settings does not claim a refusal.
- Sending without the permission reports no error and shows nothing. When the permission follows seconds later, macOS shows the notification after all. A check before sending would throw that notification away.
- With the permission the banner appears while the app is in the background and, with a delegate, also while it is in front.
- While the app is in front, macOS shows no banner when the old warning leaves Notification Center immediately before the new one arrives. That is always the case when both share an identifier, and also when the app removes the old one itself right before sending. With 300 ms in between, or with the old one removed after macOS accepted the new one, the banner appears (each measured twice). With its own identifier and the old warning left alone it appears too.
- A Dock badge that is set does not show before the question is answered, and shows as soon as the permission is given. So the request asks for badges too, and it is made at the start and not at the first warning.
- After a refusal or an approval, asking again returns at once without a question.
- Without an app bundle, `currentNotificationCenter` aborts the process, even when the binary has an embedded identifier. The app checks for the bundle before every use.
- The permission survives an update that changes the code and with it the ad hoc signature.
- The Dock badge disappears when notifications are switched off in System Settings and comes back when they are switched on, without a restart.
- A click on the notification brings the window to the front, also when it was hidden. With the plugin, a hidden window stayed hidden: the click only made the app active.
- The installed app, which had shown notifications through the old interface, was not asked: macOS granted the request at once (seen on one Mac).

Not verified:

- whether macOS asks again at the next start after the question was ignored
- whether the Dock badge stays hidden after the question itself is refused

## Considered Options

**`UserNotifications` through `objc2-user-notifications`** was chosen. `objc2`, `block2` and `objc2-foundation` were already in the dependency tree.

**The official Tauri plugin** was rejected, although the shell otherwise takes official plugins: on macOS it brings the script, the deprecated interface and the dropped errors described above.

**Granting the interface the missing permission** was rejected. It would be a right for code the interface does not need, and the tests of the shell forbid plugin permissions.

**Doing nothing** was rejected: the unused script, the deprecated interface and the silent failures would stay.

**`notify-rust` directly** was rejected. It is a third-party wrapper, and by default it uses the same deprecated interface. Version 4.19.0 reaches `UNUserNotificationCenter` only as a preview feature and through a further third-party wrapper.

**`NSUserNotification` through `objc2-foundation`** was rejected: no wrapper, but new code on a deprecated interface.

**One identifier for every warning**, so that a new one replaces the old one that describes a past situation, was built first and rejected after the measurement above: the second warning stayed silent while the app was in front. Removing the old one after sending would show the banner, but it relies on timing Apple does not document. A warning that arrives matters more than a tidy list.

## Consequences

**The app has its own system code for notifications**, with a delegate that is never freed because the center holds it only weakly. No automated test reaches the system calls; they are checked by hand in an app bundle.

**The Dock badge and the notifications share one permission.**

**`cargo tauri dev` shows no notifications**, because it runs without an app bundle.

**Waiting is limited.** macOS answers through callbacks; the app waits at most two seconds for one, away from the main thread.
