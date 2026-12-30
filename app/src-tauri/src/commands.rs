//! Thin Tauri commands without logic of their own. The logic sits in modules without a Tauri dependency;
//! `tray`, `window`, `system` and `appmenu` bind it to Tauri.

use crate::core;
use crate::{appmenu, autostart, notifications, system, tray, window};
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

/// Puts the window where it was remembered (under the symbol without a remembered position).
#[tauri::command]
pub async fn window_restore(app: tauri::AppHandle) -> Result<(), String> {
    // It may wait for the menu bar item to get its place, which the main thread has to be free for.
    tauri::async_runtime::spawn_blocking(move || window::restore(&app)).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn dock_set_badge(app: tauri::AppHandle, text: String) -> Result<(), String> {
    system::set_badge(&app, &text)
}

// Both notification commands wait for an answer of macOS, which must not hold up the main thread.

#[tauri::command]
pub async fn notification_show(body: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || notifications::send(&body)).await.map_err(|e| e.to_string())?
}

/// The notification permission as the system reports it.
#[tauri::command]
pub async fn notification_state() -> notifications::State {
    tauri::async_runtime::spawn_blocking(notifications::state).await.unwrap_or(notifications::State::Unknown)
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
