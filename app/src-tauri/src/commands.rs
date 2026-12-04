//! Thin Tauri commands: they only call modules without a Tauri dependency.

use crate::core;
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
