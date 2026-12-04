//! Events of the shell to the UI: `CustomEvent("desktop")` with a `type`. Used by the tray,
//! the application menu, the shortcut and the refresh clock.

use crate::window;
use serde_json::Value;
use tauri::{AppHandle, Manager};

/// Sends an event to the UI. Works while the window is hidden.
pub fn dispatch(app: &AppHandle, detail: Value) {
    if let Some(w) = app.get_webview_window(window::MAIN) {
        let js = format!("window.dispatchEvent(new CustomEvent('desktop', {{ detail: {detail} }}))");
        let _ = w.eval(js);
    }
}
