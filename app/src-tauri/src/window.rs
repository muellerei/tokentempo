//! The main window: show with focus, hide, place under the tray item, and remember its size and
//! position. The geometry lives in `layout`, what is remembered and when
//! in `windowstate`. Hiding on focus loss and the guard against reopening with the closing click
//! are decisions of the UI, not of the shell.

use crate::layout;
use crate::windowstate::{self, Applied, Debounce, MenuBars, Placement, Poll, Rect, Screen, Size, Verdict};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{AppHandle, LogicalPosition, LogicalSize, Manager, Monitor, PhysicalPosition, PhysicalSize, Window, WebviewWindow};

pub const MAIN: &str = "main";

/// Shell state of the main window, created once at start and handed out by Tauri.
pub struct MainWindow {
    /// Where the last tray click happened, in physical pixels of the screen the symbol is on.
    tray_area: Mutex<Option<Click>>,
    started: Instant,
    /// The interface restored the window (size, then it shows itself).
    restored: AtomicBool,
    /// Size and position the shell set itself, so its own events do not overwrite what is remembered.
    applied: Mutex<Applied>,
    debounce: Mutex<Debounce>,
    /// The menu bar height seen on each screen, so a usable area that lacks it cannot put the window under it.
    menubars: Mutex<MenuBars>,
    /// Held around every read-modify-write of `window.json` (and, before `debounce`, around taking
    /// what to write), so two writers cannot overwrite each other. No window call runs under it.
    file: Mutex<()>,
}

/// A tray click: the symbol in pixels and the pointer's x in points at that moment, when known.
#[derive(Clone, Copy)]
struct Click {
    symbol: Rect,
    cursor_x: Option<f64>,
}

impl Default for MainWindow {
    fn default() -> Self {
        MainWindow {
            tray_area: Mutex::new(None),
            started: Instant::now(),
            restored: AtomicBool::new(false),
            applied: Mutex::new(Applied::default()),
            debounce: Mutex::new(Debounce::default()),
            menubars: Mutex::new(MenuBars::default()),
            file: Mutex::new(()),
        }
    }
}

impl MainWindow {
    fn now_ms(&self) -> u64 {
        self.started.elapsed().as_millis() as u64
    }
}

fn main_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    app.get_webview_window(MAIN).ok_or_else(|| "no window".to_string())
}

fn state(app: &AppHandle) -> tauri::State<'_, MainWindow> {
    app.state::<MainWindow>()
}

/// Shows and focuses the window. It comes back where it was remembered, also on the way here
/// from the Dock, a shortcut or the menu: its screen may be gone since.
pub fn show(app: &AppHandle) -> Result<(), String> {
    let w = main_window(app)?;
    // A move still waiting for its quiet time must be in the file before the window is placed from it.
    flush(app);
    let dir = app.path().app_data_dir().map_err(|e| e.to_string())?;
    if let Err(e) = settle(app, &w, &dir) {
        eprintln!("window position: {e}");
    }
    w.show().map_err(|e| e.to_string())?;
    w.set_focus().map_err(|e| e.to_string())?;
    // Whatever put it somewhere unreachable (a stale placement, the system moving it with the Space).
    ensure_reachable(app, &w)
}

pub fn hide(app: &AppHandle) -> Result<(), String> {
    main_window(app)?.hide().map_err(|e| e.to_string())
}

/// A tray click: remember where it was, so `place` can put the window under it. The pointer lies
/// on the symbol now, which is what tells screens of different factor apart later. The pointer of
/// the click event itself would not do: tray-icon scales it with the same factor as the symbol.
pub fn tray_clicked(app: &AppHandle, rect: tauri::Rect) {
    let cursor_x = cursor_x_in_points(app);
    if let Ok(mut a) = state(app).tray_area.lock() {
        *a = Some(Click { symbol: to_pixels(&rect), cursor_x });
    }
}

/// tao reports the pointer as global points times the factor of the main screen.
fn cursor_x_in_points(app: &AppHandle) -> Option<f64> {
    let cursor = app.cursor_position().ok()?;
    let scale = app.primary_monitor().ok().flatten()?.scale_factor();
    Some(cursor.x / scale)
}

/// tray-icon reports the symbol in pixels of the screen it sits on (its position and size are
/// points times that screen's factor), so the factor given here changes nothing.
fn to_pixels(r: &tauri::Rect) -> Rect {
    let p = r.position.to_physical::<f64>(1.0);
    let s = r.size.to_physical::<f64>(1.0);
    Rect::new(p.x, p.y, s.width, s.height)
}

/// The symbol now, with the pointer of the last click only while it is still the same symbol.
fn tray_area(app: &AppHandle) -> Option<Click> {
    let clicked = state(app).tray_area.lock().ok().and_then(|a| *a);
    if let Some(Ok(Some(r))) = app.tray_by_id(crate::tray::ID).map(|t| t.rect()) {
        let symbol = to_pixels(&r);
        let cursor_x = clicked.filter(|c| c.symbol.near(&symbol)).and_then(|c| c.cursor_x);
        return Some(Click { symbol, cursor_x });
    }
    clicked
}

/// Where the window goes under the symbol, all in points: the usable area of the screen it opens on (below the menu
/// bar) and the tray item, kept only when it sits on a screen. A menu bar manager can park the item
/// far off screen; then the window goes top right.
struct Target {
    work: Rect,
    symbol: Option<Rect>,
}

/// The full frame of each screen in physical pixels, with its factor.
fn frames(monitors: &[Monitor]) -> Vec<(Rect, f64)> {
    monitors
        .iter()
        .map(|m| (Rect::new(m.position().x as f64, m.position().y as f64, m.size().width as f64, m.size().height as f64), m.scale_factor()))
        .collect()
}

fn target(app: &AppHandle, w: &WebviewWindow) -> Option<Target> {
    let monitors = app.available_monitors().unwrap_or_default();
    let full = frames(&monitors);
    let tray = tray_area(app);
    let by_tray = tray.and_then(|t| windowstate::screen_of_symbol(t.symbol, t.cursor_x, &full)).map(|i| &monitors[i]);
    let symbol = tray.zip(by_tray).map(|(t, m)| {
        Rect::from_physical(t.symbol.x, t.symbol.y, t.symbol.width, t.symbol.height, m.scale_factor())
    });
    let monitor = match by_tray {
        Some(m) => m.clone(),
        None => w.current_monitor().ok().flatten().or_else(|| app.primary_monitor().ok().flatten())?,
    };
    Some(Target { work: work_area(&monitor), symbol })
}

/// The size first, then the position under the tray item when known, otherwise top right of the
/// screen. Sets the window only; `apply_rect` notes the move as the shell's, so nothing is remembered.
fn place(app: &AppHandle) -> Result<(), String> {
    let w = main_window(app)?;
    let st = state(app);
    let dir = app.path().app_data_dir().map_err(|e| e.to_string())?;
    let at = target(app, &w).ok_or("no screen")?;
    let size = windowstate::fit(windowstate::read(&dir), at.work.size());
    let (x, y) = layout::place(size.width, at.symbol, at.work, windowstate::PLACE_MARGIN);
    // Points, not pixels: tao would divide pixels by the factor of the screen the window is on now.
    apply_rect(&st, &w, Rect::new(x as f64, y as f64, size.width, size.height))
}

/// The screens in points, full frame and usable area each. Every reading also teaches `MenuBars`.
fn screens(app: &AppHandle) -> Vec<Screen> {
    let all: Vec<Screen> = app
        .available_monitors()
        .map(|ms| {
            ms.iter()
                .map(|m| {
                    let (p, s) = (m.position(), m.size());
                    Screen { frame: Rect::from_physical(p.x as f64, p.y as f64, s.width as f64, s.height as f64, m.scale_factor()), work: work_area(m) }
                })
                .collect()
        })
        .unwrap_or_default();
    if let Ok(mut bars) = state(app).menubars.lock() {
        all.iter().for_each(|s| bars.observe(s));
    }
    all
}

/// Reads the screens once at start, while the menu bar is surely there to be seen.
pub fn note_screens(app: &AppHandle) {
    screens(app);
}

/// Moves the window back to where it can be grabbed, if it is not. The one gate for every position
/// the shell sets and for every move that does not come from it.
fn ensure_reachable(app: &AppHandle, w: &WebviewWindow) -> Result<(), String> {
    let Some(now) = window_rect(w) else { return Ok(()) };
    let fixed = reachable(app, now);
    if fixed.near(&now) {
        return Ok(());
    }
    apply_rect(&state(app), w, fixed)
}

fn reachable(app: &AppHandle, r: Rect) -> Rect {
    let screens = screens(app);
    match state(app).menubars.lock() {
        Ok(bars) => windowstate::keep_reachable(r, &screens, &bars),
        Err(_) => r,
    }
}

/// The usable area of a screen in points, with the factor of that screen.
fn work_area(m: &Monitor) -> Rect {
    let a = m.work_area();
    Rect::from_physical(a.position.x as f64, a.position.y as f64, a.size.width as f64, a.size.height as f64, m.scale_factor())
}

/// What `windowstate::decide` says about the remembered window on the screens as they are now.
fn decision(app: &AppHandle, dir: &std::path::Path) -> Placement {
    let screens = screens(app);
    let remembered = windowstate::read_rect(dir);
    match state(app).menubars.lock() {
        Ok(bars) => windowstate::decide(remembered, &screens, &bars),
        Err(_) => Placement::Fallback,
    }
}

/// Where the window is now, in points; None while it reports no size (hidden, minimised).
fn window_rect(w: &WebviewWindow) -> Option<Rect> {
    let scale = w.scale_factor().ok()?;
    let (p, s) = (w.outer_position().ok()?, w.inner_size().ok()?);
    (s.width > 0 && s.height > 0)
        .then(|| Rect::from_physical(p.x as f64, p.y as f64, s.width as f64, s.height as f64, scale))
}

/// Sets size and position the shell decided on, and notes them so the events they cause are not
/// taken for the user's.
fn apply_rect(st: &MainWindow, w: &WebviewWindow, r: Rect) -> Result<(), String> {
    let r = reachable(w.app_handle(), r);
    if let Ok(mut a) = st.applied.lock() {
        a.set_size(r.size());
        a.set_pos(r.pos());
    }
    w.set_size(LogicalSize::new(r.width, r.height)).map_err(|e| e.to_string())?;
    w.set_position(LogicalPosition::new(r.x, r.y)).map_err(|e| e.to_string())
}

/// Puts the window where it was remembered, as long as it can still be reached there (also over
/// the Dock). Out of reach on a screen it mostly lay on, it is pushed into the usable area;
/// elsewhere (screen gone) it goes under the symbol. Without a remembered position it goes there
/// every time, until the user has moved it. `window.json` is read only.
fn settle(app: &AppHandle, w: &WebviewWindow, dir: &std::path::Path) -> Result<(), String> {
    match decision(app, dir) {
        Placement::Placed(target) => {
            if window_rect(w).is_some_and(|now| now.near(&target)) {
                return Ok(());
            }
            apply_rect(&state(app), w, target)
        }
        Placement::Fallback => place(app),
    }
}

/// Puts the window where it opens: where it was remembered if that can still be reached, else
/// under the symbol, in the remembered size limited to the usable area. The interface calls it
/// first and shows the window afterwards. Without a remembered place it can block for up to
/// `SYMBOL_WAIT_MS` (the menu bar item has to get its place first), so it must not run on the
/// main thread.
pub fn restore(app: &AppHandle) -> Result<(), String> {
    let w = main_window(app)?;
    // First: the interface is alive, whatever fails below (the fallback must not show the window
    // on top of it).
    state(app).restored.store(true, Ordering::Relaxed);
    let dir = app.path().app_data_dir().map_err(|e| e.to_string())?;
    // Looked at here only to know whether the symbol matters; `settle` decides again afterwards
    // because it is also the way in from `show`, and the file or the screens may have changed.
    if matches!(decision(app, &dir), Placement::Fallback) {
        wait_for_symbol(app);
    }
    settle(app, &w, &dir)
}

/// A menu bar item made a moment ago reports the origin of an unplaced window until the system has placed it;
/// the window would go top right and jump on the first click. Waits for the frame, but not past the
/// limit (a menu bar manager may park the item off screen for good). Blocks: call it off the main
/// thread, which has to run for the item to get its place.
fn wait_for_symbol(app: &AppHandle) {
    let begun = Instant::now();
    loop {
        let full = frames(&app.available_monitors().unwrap_or_default());
        let on_screen = tray_area(app).is_some_and(|t| windowstate::symbol_on_screen(t.symbol, &full));
        let elapsed = begun.elapsed().as_millis() as u64;
        if !windowstate::symbol_wait_due(elapsed, on_screen) {
            return;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// Writes what waits for its quiet time right now: at quit, and before the window is placed from
/// the file. The timer then finds nothing.
pub fn flush(app: &AppHandle) {
    let st = state(app);
    let Ok(_file) = st.file.lock() else { return };
    let waiting = st.debounce.lock().ok().and_then(|mut d| d.take());
    if let (Some(change), Ok(dir)) = (waiting, app.path().app_data_dir()) {
        if let Err(e) = windowstate::write(&dir, &change) {
            eprintln!("window state: {e}");
        }
    }
}

/// Notes a change for the debounce and starts the timer that writes it when none is running.
fn note(app: &AppHandle, push: impl FnOnce(&mut Debounce, u64) -> bool) {
    let st = app.state::<MainWindow>();
    let start_timer = st.debounce.lock().map(|mut d| push(&mut d, st.now_ms())).unwrap_or(false);
    if start_timer {
        let app = app.clone();
        std::thread::spawn(move || write_when_quiet(&app));
    }
}

/// The window was resized: remember the size once the user has stopped for a moment.
pub fn resized(window: &Window, size: PhysicalSize<u32>) {
    let app = window.app_handle();
    let st = app.state::<MainWindow>();
    let Ok(scale) = window.scale_factor() else { return };
    let logical = size.to_logical::<f64>(scale);
    // A minimised or hidden window can report no size at all.
    if logical.width <= 0.0 || logical.height <= 0.0 {
        return;
    }
    let size = Size::new(logical.width, logical.height);
    let restored = st.restored.load(Ordering::Relaxed);
    let verdict = st.applied.lock().ok().map(|mut a| a.resize(restored, size));
    if verdict == Some(Verdict::Record) {
        note(app, |d, now| d.push_size(size, now));
    }
}

/// The window was moved: remember the position once the user has stopped for a moment.
pub fn moved(window: &Window, position: PhysicalPosition<i32>) {
    let app = window.app_handle();
    let st = app.state::<MainWindow>();
    let Ok(scale) = window.scale_factor() else { return };
    let at = Rect::from_physical(position.x as f64, position.y as f64, 0.0, 0.0, scale).pos();
    let restored = st.restored.load(Ordering::Relaxed);
    let verdict = st.applied.lock().ok().map(|mut a| a.moved(restored, at));
    // A move the shell did not make (the system, a drag) may leave the window where it cannot be
    // grabbed. Only the rare fix leaves the event: a window call from inside its own event could
    // wait on itself.
    let size = window.inner_size().ok().map(|s| s.to_logical::<f64>(scale));
    if let (Some(size), Ok(true), Some(w)) = (size, window.is_visible(), app.get_webview_window(MAIN)) {
        let now = Rect::new(at.x, at.y, size.width, size.height);
        if size.width > 0.0 && !reachable(app, now).near(&now) {
            let app = app.clone();
            std::thread::spawn(move || {
                if let Err(e) = ensure_reachable(&app, &w) {
                    eprintln!("window position: {e}");
                }
            });
        }
    }
    match verdict {
        Some(Verdict::Record) => note(app, |d, now| d.push_position(at, now)),
        // Where the shell put the window: what an earlier event of the same change noted is not the user's.
        Some(Verdict::Own) => {
            if let Ok(mut d) = st.debounce.lock() {
                d.drop_position();
            }
        }
        _ => {}
    }
}

fn write_when_quiet(app: &AppHandle) {
    let st = app.state::<MainWindow>();
    loop {
        // The file lock first and across the write, so a flush cannot slip a newer change in
        // between and have this older one land on top of it.
        let Ok(file) = st.file.lock() else { return };
        let poll = match st.debounce.lock() {
            Ok(mut d) => d.poll(st.now_ms()),
            Err(_) => return,
        };
        match poll {
            Poll::Idle => return,
            Poll::Wait(ms) => {
                drop(file);
                std::thread::sleep(Duration::from_millis(ms));
            }
            Poll::Due(change) => {
                if let Ok(dir) = app.path().app_data_dir() {
                    if let Err(e) = windowstate::write(&dir, &change) {
                        eprintln!("window state: {e}");
                    }
                }
                return;
            }
        }
    }
}

/// The window starts hidden; if the interface never restores it (broken page), show it anyway.
pub fn show_if_not_restored(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(windowstate::FALLBACK_MS));
        let st = app.state::<MainWindow>();
        if windowstate::fallback_due(st.now_ms(), st.restored.load(Ordering::Relaxed)) {
            let _ = show(&app);
        }
    });
}
