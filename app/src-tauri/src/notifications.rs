//! Notifications through `UserNotifications`. The decisions take no Tauri and no ObjC types, so
//! `cargo test` checks them without an app; only the functions below them touch the system.

use block2::{DynBlock, RcBlock};
use objc2::rc::Retained;
use objc2::runtime::{Bool, NSObject, NSObjectProtocol, ProtocolObject};
use objc2::{define_class, msg_send, AnyThread};
use objc2_foundation::{NSBundle, NSError, NSString, NSUUID};
use objc2_user_notifications::{
    UNAuthorizationOptions, UNMutableNotificationContent, UNNotification, UNNotificationPresentationOptions,
    UNNotificationRequest, UNNotificationSettings, UNUserNotificationCenter, UNUserNotificationCenterDelegate,
};
use std::ptr::NonNull;
use std::sync::mpsc::{channel, Receiver};
use std::time::Duration;

const TITLE: &str = "TokenTempo";

/// How long a caller waits for macOS to call a completion handler.
const LIMIT: Duration = Duration::from_secs(2);

#[derive(Clone, Copy, PartialEq, Debug, serde::Serialize)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Allowed,
    Denied,
    Undecided,
    Unknown,
}

/// Raw value of `UNAuthorizationStatus`; provisional counts as allowed.
pub fn state_from(raw: isize) -> State {
    match raw {
        0 => State::Undecided,
        1 => State::Denied,
        2 | 3 => State::Allowed,
        _ => State::Unknown,
    }
}

/// `currentNotificationCenter` aborts the process outside an app bundle, even with an embedded identifier.
pub fn in_app_bundle(bundle_path: &str) -> bool {
    bundle_path.ends_with(".app")
}

/// Waits for the answer of a completion handler; None when macOS stays silent.
pub fn wait_for<T>(answer: Receiver<T>, limit: Duration) -> Option<T> {
    answer.recv_timeout(limit).ok()
}

define_class!(
    #[unsafe(super(NSObject))]
    struct Delegate;

    unsafe impl NSObjectProtocol for Delegate {}

    unsafe impl UNUserNotificationCenterDelegate for Delegate {
        // Without this answer macOS shows nothing while the app is active, which it still is
        // after Esc has hidden the window.
        #[unsafe(method(userNotificationCenter:willPresentNotification:withCompletionHandler:))]
        fn will_present(
            &self,
            _center: &UNUserNotificationCenter,
            _notification: &UNNotification,
            done: &DynBlock<dyn Fn(UNNotificationPresentationOptions)>,
        ) {
            done.call((UNNotificationPresentationOptions::Banner | UNNotificationPresentationOptions::List,));
        }
    }
);

/// The only way to the center, so that no call can skip the bundle check.
fn center() -> Option<Retained<UNUserNotificationCenter>> {
    let path = NSBundle::mainBundle().bundlePath().to_string();
    in_app_bundle(&path).then(UNUserNotificationCenter::currentNotificationCenter)
}

/// Installs the delegate and asks for the permission. The Dock badge needs the same permission.
/// It asks on every start: macOS answers an already decided question without showing anything.
pub fn start() {
    let Some(center) = center() else { return };
    // SAFETY: `init` of an NSObject subclass without instance variables.
    let delegate: Retained<Delegate> = unsafe { msg_send![Delegate::alloc(), init] };
    center.setDelegate(Some(ProtocolObject::from_ref(&*delegate)));
    // The center holds its delegate weakly, so it has to live as long as the process.
    std::mem::forget(delegate);
    // The answer steers nothing: it can say no although the user allows it seconds later.
    let answer = RcBlock::new(|_granted: Bool, error: *mut NSError| {
        // SAFETY: the pointer is null or an NSError that is valid during the call.
        if let Some(error) = unsafe { error.as_ref() } {
            eprintln!("notification permission: {}", error.localizedDescription());
        }
    });
    center.requestAuthorizationWithOptions_completionHandler(
        UNAuthorizationOptions::Alert | UNAuthorizationOptions::Badge,
        &answer,
    );
}

/// The permission as the system reports it now. Blocks up to the limit, so not for the main thread.
pub fn state() -> State {
    let Some(center) = center() else { return State::Unknown };
    let (tx, rx) = channel();
    let answer = RcBlock::new(move |settings: NonNull<UNNotificationSettings>| {
        // SAFETY: the settings object is valid during the call.
        let status = unsafe { settings.as_ref() }.authorizationStatus();
        let _ = tx.send(state_from(status.0));
    });
    center.getNotificationSettingsWithCompletionHandler(&answer);
    wait_for(rx, LIMIT).unwrap_or(State::Unknown)
}

/// Every warning gets its own identifier. With a shared one macOS replaces the warning that is still
/// in Notification Center, and while the app is active it then shows no banner for the new one.
fn new_identifier() -> Retained<NSString> {
    NSUUID::UUID().UUIDString()
}

/// Sends without looking at the permission first: macOS reports no error without it and still shows
/// the notification when the user allows it shortly afterwards. Blocks like `state`.
pub fn send(body: &str) -> Result<(), String> {
    let center = center().ok_or("notifications need the app bundle")?;
    let content = UNMutableNotificationContent::new();
    content.setTitle(&NSString::from_str(TITLE));
    content.setBody(&NSString::from_str(body));
    let request = UNNotificationRequest::requestWithIdentifier_content_trigger(&new_identifier(), &content, None);
    let (tx, rx) = channel();
    let answer = RcBlock::new(move |error: *mut NSError| {
        // SAFETY: the pointer is null or an NSError that is valid during the call.
        let error = unsafe { error.as_ref() }.map(|e| e.localizedDescription().to_string());
        let _ = tx.send(error.map_or(Ok(()), Err));
    });
    center.addNotificationRequest_withCompletionHandler(&request, Some(&answer));
    wait_for(rx, LIMIT).ok_or("no answer from macOS")?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    #[test]
    fn state_follows_the_authorization_status() {
        assert_eq!(state_from(0), State::Undecided);
        assert_eq!(state_from(1), State::Denied);
        assert_eq!(state_from(2), State::Allowed);
        assert_eq!(state_from(3), State::Allowed);
        assert_eq!(state_from(4), State::Unknown);
    }

    #[test]
    fn state_names_are_what_the_ui_reads() {
        let all = [State::Allowed, State::Denied, State::Undecided, State::Unknown];
        assert_eq!(serde_json::to_string(&all).unwrap(), r#"["allowed","denied","undecided","unknown"]"#);
    }

    #[test]
    fn only_a_path_to_an_app_is_a_bundle() {
        assert!(in_app_bundle("/Applications/Example.app"));
        assert!(!in_app_bundle("/work/target/debug"));
    }

    #[test]
    fn an_answer_is_passed_on() {
        let (tx, rx) = channel();
        tx.send(7).unwrap();
        assert_eq!(wait_for(rx, Duration::from_millis(50)), Some(7));
    }

    #[test]
    fn silence_ends_after_the_limit() {
        // The sender stays alive: macOS holds on to a completion handler it never calls.
        let (_tx, rx) = channel::<()>();
        let (limit, before) = (Duration::from_millis(30), Instant::now());
        assert_eq!(wait_for(rx, limit), None);
        assert!(before.elapsed() >= limit);
    }

    #[test]
    fn every_warning_has_its_own_identifier() {
        assert_ne!(new_identifier(), new_identifier());
    }

    #[test]
    fn without_a_bundle_the_state_is_unknown() {
        assert_eq!(state(), State::Unknown);
    }

    #[test]
    fn without_a_bundle_sending_fails() {
        assert!(send("test").is_err());
    }

    #[test]
    fn without_a_bundle_start_does_nothing() {
        start();
    }
}
