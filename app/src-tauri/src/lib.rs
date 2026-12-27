pub mod appmenu;
pub mod autostart;
pub mod commands;
pub mod core;
pub mod events;
pub mod icon;
pub mod layout;
pub mod menu;
pub mod notifications;
pub mod system;
pub mod ticker;
pub mod tray;
pub mod window;
pub mod windowstate;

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
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(window::MainWindow::default())
        .invoke_handler(tauri::generate_handler![
            commands::core,
            commands::core_installed,
            commands::tray_set,
            commands::window_show,
            commands::window_hide,
            commands::window_restore,
            commands::dock_set_badge,
            commands::notification_show,
            commands::notification_state,
            commands::shortcut_register,
            commands::app_menu_set,
            commands::autostart_get,
            commands::autostart_set
        ])
        .menu(|app| appmenu::build(app, &appmenu::default_spec()))
        .on_menu_event(|app, event| appmenu::clicked(app, event.id().as_ref()))
        .setup(|app| {
            // First start: switch the login item on (the marker keeps later choices of the user).
            if let Ok(dir) = app.path().app_data_dir() {
                if let Err(e) = autostart::first_run(&dir, autostart::LoginItem::enable) {
                    eprintln!("autostart: {e}");
                }
            }
            notifications::start();
            window::note_screens(app.handle());
            window::show_if_not_restored(app.handle());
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
            match event {
                WindowEvent::CloseRequested { api, .. } => {
                    api.prevent_close();
                    let _ = window.hide();
                }
                WindowEvent::Resized(size) => window::resized(window, *size),
                WindowEvent::Moved(position) => window::moved(window, *position),
                _ => {}
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building the app");

    app.run(|app, event| {
        // A click on the Dock icon or on a notification brings the window back.
        match event {
            RunEvent::Reopen { .. } => {
                let _ = window::show(app);
            }
            // A move or resize from the last half second would otherwise be lost.
            RunEvent::Exit => window::flush(app),
            _ => {}
        }
    });
}
