//! What the shell does for the system: Dock badge, notification, notification settings, the
//! global shortcut. Thin wrappers; the facts they rely on live in `menu`.

use crate::events::dispatch;
use crate::{menu, window};
use serde_json::json;
use std::process::Command;
use tauri::{AppHandle, Manager};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};
use tauri_plugin_notification::NotificationExt;

/// Sets the Dock badge; empty text removes it.
pub fn set_badge(app: &AppHandle, text: &str) -> Result<(), String> {
    let w = app.get_webview_window(window::MAIN).ok_or("no window")?;
    let label = Some(text.to_string()).filter(|t| !t.is_empty());
    w.set_badge_label(label).map_err(|e| e.to_string())
}

pub fn notify(app: &AppHandle, body: &str) -> Result<(), String> {
    app.notification().builder().title("TokenTempo").body(body).show().map_err(|e| e.to_string())
}

/// State of the notification permission as the plugin reports it (always "granted" on the desktop).
pub fn notification_state(app: &AppHandle) -> String {
    app.notification().permission_state().map(|s| s.to_string()).unwrap_or_else(|_| "unavailable".into())
}

/// Opens the notification pane of the system settings. No shell: `open` gets an argument list.
pub fn open_notification_settings() -> Result<(), String> {
    Command::new("open").arg(menu::NOTIFICATION_SETTINGS_URL).spawn().map(|_| ()).map_err(|e| e.to_string())
}

/// Registers one of the allowed shortcuts: it brings the window to the front and tells the UI.
pub fn register_shortcut(app: &AppHandle, accelerator: &str) -> Result<(), String> {
    if !menu::shortcut_allowed(accelerator) {
        return Err(format!("shortcut not allowed: {accelerator}"));
    }
    let shortcut: Shortcut = accelerator.parse().map_err(|e| format!("{e}"))?;
    let gs = app.global_shortcut();
    if gs.is_registered(shortcut) {
        return Ok(());
    }
    let name = accelerator.to_string();
    gs.on_shortcut(shortcut, move |app, _, ev| {
        if ev.state == ShortcutState::Pressed {
            let _ = window::show(app);
            dispatch(app, json!({ "type": "shortcut", "accelerator": name }));
        }
    })
    .map_err(|e| e.to_string())
}
