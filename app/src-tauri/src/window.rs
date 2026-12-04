//! The popover window: show with focus, hide, place under the tray item.
//! The geometry lives in `layout`. Hiding on focus loss and the guard against reopening with
//! the closing click are decisions of the UI, not of the shell.

use crate::layout::{self, Area};
use std::sync::Mutex;
use tauri::{AppHandle, Manager, PhysicalPosition, Rect, WebviewWindow};

pub const MAIN: &str = "main";

/// Shell state for the popover, created once at start and handed out by Tauri.
#[derive(Default)]
pub struct Popover {
    /// Where the last tray click happened, in physical pixels.
    tray_area: Mutex<Option<Area>>,
}

fn main_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    app.get_webview_window(MAIN).ok_or_else(|| "no window".to_string())
}

fn state(app: &AppHandle) -> tauri::State<'_, Popover> {
    app.state::<Popover>()
}

pub fn show(app: &AppHandle) -> Result<(), String> {
    let w = main_window(app)?;
    w.show().map_err(|e| e.to_string())?;
    w.set_focus().map_err(|e| e.to_string())
}

pub fn hide(app: &AppHandle) -> Result<(), String> {
    main_window(app)?.hide().map_err(|e| e.to_string())
}

/// A tray click: remember where it was, so `place` can put the window under it.
pub fn tray_clicked(app: &AppHandle, rect: Rect) {
    if let Ok(w) = main_window(app) {
        if let Ok(mut a) = state(app).tray_area.lock() {
            *a = Some(to_area(&rect, w.scale_factor().unwrap_or(1.0)));
        }
    }
}

fn to_area(r: &Rect, scale: f64) -> Area {
    let p = r.position.to_physical::<f64>(scale);
    let s = r.size.to_physical::<f64>(scale);
    Area::new(p.x, p.y, s.width as f64, s.height as f64)
}

fn tray_area(app: &AppHandle, scale: f64) -> Option<Area> {
    if let Some(Ok(Some(r))) = app.tray_by_id("main").map(|t| t.rect()) {
        return Some(to_area(&r, scale));
    }
    state(app).tray_area.lock().ok().and_then(|a| *a)
}

/// Usable screen area (below the menu bar) plus the tray item, kept only when it sits on a
/// screen. A menu bar manager can park the item far off screen; then the window goes top right.
fn screen_and_tray(app: &AppHandle, w: &WebviewWindow, tray: Option<Area>) -> Option<(Area, Option<Area>)> {
    let by_tray = tray.and_then(|t| app.monitor_from_point(t.x + t.w / 2.0, t.y + t.h / 2.0).ok().flatten());
    let on_screen = by_tray.is_some();
    let monitor = by_tray
        .or_else(|| w.current_monitor().ok().flatten())
        .or_else(|| app.primary_monitor().ok().flatten())?;
    let a = monitor.work_area();
    let screen = Area::new(a.position.x as f64, a.position.y as f64, a.size.width as f64, a.size.height as f64);
    Some((screen, tray.filter(|_| on_screen)))
}

/// Only `top_right` exists: under the tray item when known, otherwise top right of the screen.
pub fn place(app: &AppHandle, anchor: &str, margin: f64) -> Result<(), String> {
    if anchor != "top_right" {
        return Err(format!("unknown anchor: {anchor}"));
    }
    let w = main_window(app)?;
    let scale = w.scale_factor().map_err(|e| e.to_string())?;
    let tray = tray_area(app, scale);
    let (screen, tray) = screen_and_tray(app, &w, tray).ok_or("no screen")?;
    let width = w.outer_size().map_err(|e| e.to_string())?.width as f64;
    let (x, y) = layout::place(width, tray, screen, margin.max(0.0) * scale);
    w.set_position(PhysicalPosition::new(x, y)).map_err(|e| e.to_string())
}
