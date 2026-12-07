pub mod appmenu;
pub mod autostart;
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
    // Before Tauri and the single-instance plugin: that plugin would hand the switch to a running
    // instance instead of acting on it.
    if autostart::unregister_requested(std::env::args()) {
        match autostart::LoginItem::disable() {
            Ok(()) => std::process::exit(0),
            Err(e) => {
                eprintln!("unregister login item: {e}");
                std::process::exit(1);
            }
        }
    }
    let app = tauri::Builder::default()
        // First plugin: a second start brings the window of the running instance forward and exits.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            let _ = window::show(app);
        }))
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
            commands::app_menu_set,
            commands::autostart_get,
            commands::autostart_set
        ])
        .menu(|app| appmenu::build(app, &appmenu::default_spec()))
        .on_menu_event(|app, event| appmenu::clicked(app, event.id().as_ref()))
        .setup(|app| {
            // Installations from before the system login item still carry a LaunchAgent plist.
            if let Ok(home) = app.path().home_dir() {
                let plist = home.join("Library/LaunchAgents/TokenTempo.plist");
                if let Err(e) = autostart::migrate_legacy(&plist, autostart::LoginItem::enable) {
                    eprintln!("autostart: {e}");
                }
            }
            // First start: switch the login item on (the marker keeps later choices of the user).
            if let Ok(dir) = app.path().app_data_dir() {
                if let Err(e) = autostart::first_run(&dir, autostart::LoginItem::enable) {
                    eprintln!("autostart: {e}");
                }
            }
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
