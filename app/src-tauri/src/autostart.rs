//! The login item: first-run rule, the unregister switch. The decisions
//! take closures and no Tauri types, so `cargo test` checks them without an app; only `LoginItem`
//! touches the system.
//!
//! The first start is recognised by a marker file in the app data folder, not by the UI storage:
//! a cleared `localStorage` must not switch the login item back on.

use objc2_service_management::{kSMErrorAlreadyRegistered, SMAppService, SMAppServiceStatus};
use std::fs;
use std::path::Path;

/// Command line switch that unregisters the login item and exits, for `tokentempo teardown`.
pub const UNREGISTER_ARG: &str = "--unregister-login-item";

/// True when the first real argument (after the program name) asks to unregister the login item.
pub fn unregister_requested<I: IntoIterator<Item = String>>(args: I) -> bool {
    args.into_iter().nth(1).as_deref() == Some(UNREGISTER_ARG)
}

/// The login item of this app (`SMAppService.mainApp`, macOS 13+). The name and icon in the system
/// settings come from the app bundle, which a LaunchAgent plist pointing at the binary cannot give.
pub struct LoginItem;

impl LoginItem {
    fn status() -> SMAppServiceStatus {
        // SAFETY: plain ObjC calls without arguments; the service object lives for the call.
        unsafe { SMAppService::mainAppService().status() }
    }

    /// Only `Enabled` counts: `RequiresApproval` means the system will not start the app.
    pub fn is_enabled() -> bool {
        Self::status() == SMAppServiceStatus::Enabled
    }

    pub fn enable() -> Result<(), String> {
        // SAFETY: as above; the error is returned as an owned NSError, never as a raw pointer.
        match unsafe { SMAppService::mainAppService().registerAndReturnError() } {
            Ok(()) => Ok(()),
            Err(e) if e.code() == kSMErrorAlreadyRegistered as isize => Ok(()),
            Err(e) => Err(e.localizedDescription().to_string()),
        }
    }

    /// Succeeds when it was not registered at all.
    pub fn disable() -> Result<(), String> {
        if matches!(Self::status(), SMAppServiceStatus::NotRegistered | SMAppServiceStatus::NotFound) {
            return Ok(());
        }
        // SAFETY: as above.
        unsafe { SMAppService::mainAppService().unregisterAndReturnError() }
            .map_err(|e| e.localizedDescription().to_string())
    }
}

pub const MARKER: &str = "first-run-done";

/// Runs `enable` when the marker is missing, then creates the marker. Returns whether it ran.
/// A failing `enable` leaves no marker, so the next start tries again.
pub fn first_run(dir: &Path, enable: impl FnOnce() -> Result<(), String>) -> Result<bool, String> {
    let marker = dir.join(MARKER);
    if marker.exists() {
        return Ok(false);
    }
    enable()?;
    fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    fs::write(&marker, b"").map_err(|e| e.to_string())?;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    fn args(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn unregister_switch_is_the_first_argument_only() {
        assert!(unregister_requested(args(&["app", "--unregister-login-item"])));
        assert!(!unregister_requested(args(&["app"])));
        assert!(!unregister_requested(args(&["app", "--other"])));
        assert!(!unregister_requested(args(&["app", "x", "--unregister-login-item"])));
        // The program name itself is never a switch.
        assert!(!unregister_requested(args(&["--unregister-login-item"])));
    }

    fn scratch(name: &str) -> std::path::PathBuf {
        let p = std::env::temp_dir().join(format!("tt-autostart-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&p);
        p
    }

    #[test]
    fn missing_marker_enables_and_creates_it_even_without_the_folder() {
        let dir = scratch("first").join("nested");
        let calls = Cell::new(0);
        let ran = first_run(&dir, || { calls.set(calls.get() + 1); Ok(()) }).unwrap();
        assert!(ran);
        assert_eq!(calls.get(), 1);
        assert!(dir.join(MARKER).is_file());
    }

    #[test]
    fn existing_marker_leaves_the_login_item_alone() {
        let dir = scratch("again");
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join(MARKER), b"").unwrap();
        let ran = first_run(&dir, || panic!("must not enable")).unwrap();
        assert!(!ran);
    }

    #[test]
    fn failed_enable_leaves_no_marker_so_the_next_start_retries() {
        let dir = scratch("fail");
        let r = first_run(&dir, || Err("denied".into()));
        assert_eq!(r, Err("denied".to_string()));
        assert!(!dir.join(MARKER).exists());
    }
}
