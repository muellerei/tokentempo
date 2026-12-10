//! The application menu bar. Built once at start with the standard entries; the UI replaces
//! it through `Menu.setApplicationMenu`. Clicks go back as `{type: "app-menu", index}`.

use crate::events::dispatch;
use crate::menu::{self, AppMenu, Entry};
use serde_json::json;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::{AppHandle, Manager, Wry};

pub const CLOSE_ID: &str = "close-window";

/// Menu bar: app menu (entries of the UI, then Hide and Quit), optional Edit menu, Window menu.
/// The window has no frame, so the predefined "Close Window" cannot close it; Cmd+W is a
/// custom item that hides the window instead.
pub fn build(app: &AppHandle, spec: &AppMenu) -> tauri::Result<Menu<Wry>> {
    let app_sub = Submenu::new(app, &spec.title, true)?;
    for (i, entry) in spec.items.iter().enumerate() {
        match entry {
            Entry::Item { label, enabled } => {
                app_sub.append(&MenuItem::with_id(app, menu::app_entry_id(i), label, *enabled, None::<&str>)?)?
            }
            Entry::Separator => app_sub.append(&PredefinedMenuItem::separator(app)?)?,
        }
    }
    if !spec.items.is_empty() {
        app_sub.append(&PredefinedMenuItem::separator(app)?)?;
    }
    app_sub.append(&PredefinedMenuItem::hide(app, Some(&spec.name("hide")))?)?;
    app_sub.append(&PredefinedMenuItem::hide_others(app, Some(&spec.name("hideOthers")))?)?;
    app_sub.append(&PredefinedMenuItem::separator(app)?)?;
    app_sub.append(&PredefinedMenuItem::quit(app, Some(&spec.name("quit")))?)?;

    let close = MenuItem::with_id(app, CLOSE_ID, &spec.close_label, true, Some("CmdOrCtrl+W"))?;
    let window = Submenu::with_items(app, &spec.window_title, true, &[&close])?;

    let menu = Menu::new(app)?;
    menu.append(&app_sub)?;
    if spec.edit {
        let edit = Submenu::with_items(
            app,
            &spec.edit_title,
            true,
            &[
                &PredefinedMenuItem::undo(app, Some(&spec.name("undo")))?,
                &PredefinedMenuItem::redo(app, Some(&spec.name("redo")))?,
                &PredefinedMenuItem::separator(app)?,
                &PredefinedMenuItem::cut(app, Some(&spec.name("cut")))?,
                &PredefinedMenuItem::copy(app, Some(&spec.name("copy")))?,
                &PredefinedMenuItem::paste(app, Some(&spec.name("paste")))?,
                &PredefinedMenuItem::select_all(app, Some(&spec.name("selectAll")))?,
            ],
        )?;
        menu.append(&edit)?;
    }
    menu.append(&window)?;
    Ok(menu)
}

/// The menu before the UI sends its own.
pub fn default_spec() -> AppMenu {
    let mut spec = AppMenu::new("TokenTempo");
    spec.edit = true;
    spec
}

/// Replaces the menu bar. Everything is parsed before the old menu goes.
pub fn set(app: &AppHandle, items: &serde_json::Value) -> Result<(), String> {
    let spec = menu::parse_app_menu(items)?;
    let menu = build(app, &spec).map_err(|e| e.to_string())?;
    app.set_menu(menu).map_err(|e| e.to_string())?;
    Ok(())
}

/// Menu events of the shell itself: Cmd+W hides the window, entries of the UI go back to it.
pub fn clicked(app: &AppHandle, id: &str) {
    if id == CLOSE_ID {
        if let Some(w) = app.get_webview_window(crate::window::MAIN) {
            let _ = w.hide();
        }
    } else if let Some(index) = menu::app_index_of_id(id) {
        dispatch(app, json!({ "type": "app-menu", "index": index }));
    }
}
