pub mod appmenu;
pub mod commands;
pub mod core;
pub mod events;
pub mod icon;
pub mod layout;
pub mod menu;
pub mod system;
pub mod ticker;
pub mod tray;
pub mod window;

use crate::events::dispatch;
use tauri::{Manager, RunEvent, WindowEvent};

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(window::Popover::default())
        .invoke_handler(tauri::generate_handler![
            commands::core,
            commands::core_installed,
            commands::tray_set,
            commands::window_show,
            commands::window_hide,
            commands::window_place,
            commands::permission_state,
            commands::permission_manage,
            commands::dock_set_badge,
            commands::notification_show,
            commands::shortcut_register,
            commands::app_menu_set
        ])
        .menu(|app| appmenu::build(app, &appmenu::default_spec()))
        .on_menu_event(|app, event| appmenu::clicked(app, event.id().as_ref()))
        .setup(|app| {
            // The refresh clock: the UI timer is throttled while the window is hidden.
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                ticker::run(ticker::INTERVAL, || {
                    dispatch(&handle, serde_json::json!({ "type": "tick" }));
                    true
                })
            });
            Ok(())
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
