//! The menu bar item: template image, title, tooltip, and either a menu or a plain click.
//! Clicks go back to the UI as `CustomEvent("desktop")`; the adapter maps them to the
//! `click` functions the UI handed over.

use crate::icon;
use crate::menu::{self, Entry};
use crate::window;
use serde::Deserialize;
use serde_json::{json, Value};
use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, Wry};

const ID: &str = "main";

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Options {
    pub icon: Option<String>,
    pub title: Option<String>,
    pub tool_tip: Option<String>,
    /// Present: menu mode. Absent: click mode.
    pub menu: Option<Value>,
}

/// Sends an event to the UI. Works while the window is hidden.
fn dispatch(app: &AppHandle, detail: Value) {
    if let Some(w) = app.get_webview_window(window::MAIN) {
        let js = format!("window.dispatchEvent(new CustomEvent('desktop', {{ detail: {detail} }}))");
        let _ = w.eval(js);
    }
}

fn build(app: &AppHandle) -> Result<TrayIcon, String> {
    TrayIconBuilder::with_id(ID)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, ev| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, rect, .. } = ev {
                let app = tray.app_handle();
                window::tray_clicked(app, rect);
                dispatch(app, json!({ "type": "tray-click" }));
            }
        })
        .on_menu_event(|app, ev| {
            if let Some(index) = menu::index_of_id(ev.id().as_ref()) {
                dispatch(app, json!({ "type": "menu", "index": index }));
            }
        })
        .build(app)
        .map_err(|e| e.to_string())
}

fn build_menu(app: &AppHandle, entries: &[Entry]) -> Result<Menu<Wry>, String> {
    let menu = Menu::new(app).map_err(|e| e.to_string())?;
    for (i, entry) in entries.iter().enumerate() {
        match entry {
            Entry::Item { label, enabled } => {
                let item = MenuItem::with_id(app, menu::entry_id(i), label, *enabled, None::<&str>)
                    .map_err(|e| e.to_string())?;
                menu.append(&item).map_err(|e| e.to_string())?;
            }
            Entry::Separator => {
                let sep = PredefinedMenuItem::separator(app).map_err(|e| e.to_string())?;
                menu.append(&sep).map_err(|e| e.to_string())?;
            }
        }
    }
    Ok(menu)
}

/// Creates the item on first use, then updates it. Returns true when applied.
pub fn set(app: &AppHandle, o: Options) -> Result<bool, String> {
    // Parse everything before touching the item, so a bad call changes nothing.
    let entries = o.menu.as_ref().map(menu::parse_menu).transpose()?;
    let png = o.icon.as_deref().map(icon::png_from_data_url).transpose()?;
    let image = png.as_deref().map(Image::from_bytes).transpose().map_err(|e| e.to_string())?;

    let tray = match app.tray_by_id(ID) {
        Some(t) => t,
        None => build(app)?,
    };
    let e = |r: tauri::Result<()>| r.map_err(|e| e.to_string());
    match image {
        Some(img) => e(tray.set_icon_templated(Some(img)))?,
        None => e(tray.set_icon(None))?,
    }
    e(tray.set_title(o.title.filter(|t| !t.is_empty())))?;
    e(tray.set_tooltip(o.tool_tip))?;
    match entries {
        Some(list) => {
            e(tray.set_menu(Some(build_menu(app, &list)?)))?;
            e(tray.set_show_menu_on_left_click(true))?;
        }
        None => {
            e(tray.set_menu(None::<Menu<Wry>>))?;
            e(tray.set_show_menu_on_left_click(false))?;
        }
    }
    Ok(true)
}
