//! Thin Tauri commands: they only call modules without a Tauri dependency.

use crate::core;
use crate::{menu, tray, window};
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
pub fn permission_state(name: String) -> &'static str {
    menu::permission_state(&name)
}
