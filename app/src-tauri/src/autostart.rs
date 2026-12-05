//! First-run rule for the login item. No Tauri types: `cargo test` checks it without an app.
//!
//! The first start is recognised by a marker file in the app data folder, not by the UI storage:
//! a cleared `localStorage` must not switch the login item back on.

use std::fs;
use std::path::Path;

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
