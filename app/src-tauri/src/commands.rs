//! Thin Tauri commands: they only call modules without a Tauri dependency.

use crate::core;
use crate::{appmenu, autostart, menu, system, tray, window};
use serde_json::{json, Value};

/// Runs one of the fixed core calls. A rejected argument list is an error.
#[tauri::command]
pub async fn core(args: Vec<String>) -> Result<Value, String> {
    let out = tauri::async_runtime::spawn_blocking(move || core::run(&args))
        .await
        .map_err(|e| e.to_string())??;
    Ok(json!({ "code": out.code, "stdout": out.stdout, "stderr": out.stderr }))
}

/// True when the core program exists.
#[tauri::command]
pub fn core_installed() -> bool {
    core::installed()
}

/// Sets or updates the menu bar item.
#[tauri::command]
pub fn tray_set(app: tauri::AppHandle, options: tray::Options) -> Result<bool, String> {
    tray::set(&app, options)
}

#[tauri::command]
pub fn window_show(app: tauri::AppHandle) -> Result<(), String> {
    window::show(&app)
}

#[tauri::command]
pub fn window_hide(app: tauri::AppHandle) -> Result<(), String> {
    window::hide(&app)
}

#[tauri::command]
pub fn window_place(app: tauri::AppHandle, anchor: String, margin: f64) -> Result<(), String> {
    window::place(&app, &anchor, margin)
}

#[tauri::command]
pub fn permission_state(app: tauri::AppHandle, name: String) -> String {
    match name.as_str() {
        "notifications" => system::notification_state(&app),
        _ => menu::permission_state(&name).to_string(),
    }
}

/// Opens the notification pane of the system settings.
#[tauri::command]
pub fn permission_manage() -> Result<(), String> {
    system::open_notification_settings()
}

#[tauri::command]
pub fn dock_set_badge(app: tauri::AppHandle, text: String) -> Result<(), String> {
    system::set_badge(&app, &text)
}

#[tauri::command]
pub fn notification_show(app: tauri::AppHandle, body: String) -> Result<(), String> {
    system::notify(&app, &body)
}

#[tauri::command]
pub fn shortcut_register(app: tauri::AppHandle, accelerator: String) -> Result<(), String> {
    system::register_shortcut(&app, &accelerator)
}

/// Replaces the application menu.
#[tauri::command]
pub fn app_menu_set(app: tauri::AppHandle, items: Value) -> Result<(), String> {
    appmenu::set(&app, &items)
}

/// State of the login item as the system reports it (only `Enabled` counts as on).
#[tauri::command]
pub fn autostart_get() -> bool {
    autostart::LoginItem::is_enabled()
}

/// Switches the login item on or off and returns the state the system reports afterwards.
#[tauri::command]
pub fn autostart_set(on: bool) -> Result<bool, String> {
    if on { autostart::LoginItem::enable() } else { autostart::LoginItem::disable() }?;
    Ok(autostart::LoginItem::is_enabled())
}
