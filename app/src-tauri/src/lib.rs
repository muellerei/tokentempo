pub mod commands;
pub mod core;
pub mod icon;
pub mod layout;
pub mod menu;
pub mod tray;
pub mod window;

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::{Manager, RunEvent, WindowEvent};

const CLOSE_ID: &str = "close-window";

/// Standard app menu. The window has no frame, so the predefined "Close Window" cannot
/// close it; Cmd+W is a custom item that hides the window instead.
fn app_menu(app: &tauri::AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let app_sub = Submenu::with_items(
        app,
        "TokenTempo",
        true,
        &[
            &PredefinedMenuItem::hide(app, None)?,
            &PredefinedMenuItem::hide_others(app, None)?,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::quit(app, None)?,
        ],
    )?;
    let edit = Submenu::with_items(
        app,
        "Bearbeiten",
        true,
        &[
            &PredefinedMenuItem::undo(app, None)?,
            &PredefinedMenuItem::redo(app, None)?,
            &PredefinedMenuItem::separator(app)?,
            &PredefinedMenuItem::cut(app, None)?,
            &PredefinedMenuItem::copy(app, None)?,
            &PredefinedMenuItem::paste(app, None)?,
            &PredefinedMenuItem::select_all(app, None)?,
        ],
    )?;
    let close = MenuItem::with_id(app, CLOSE_ID, "Fenster schließen", true, Some("CmdOrCtrl+W"))?;
    let window = Submenu::with_items(app, "Fenster", true, &[&close])?;
    Menu::with_items(app, &[&app_sub, &edit, &window])
}

pub fn run() {
    let app = tauri::Builder::default()
        .manage(window::Popover::default())
        .invoke_handler(tauri::generate_handler![
            commands::core,
            commands::core_installed,
            commands::tray_set,
            commands::window_show,
            commands::window_hide,
            commands::window_place,
            commands::permission_state
        ])
        .menu(|app| app_menu(app))
        .on_menu_event(|app, event| {
            if event.id().as_ref() == CLOSE_ID {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = w.hide();
                }
            }
        })
        .on_window_event(|window, event| {
            // Closing (including Cmd+W) hides the window; the app keeps running.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building the app");

    app.run(|app, event| {
        // Click on the Dock icon brings the window back.
        if let RunEvent::Reopen { .. } = event {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.show();
                let _ = w.set_focus();
            }
        }
    });
}
