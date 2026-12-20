//! What the shell remembers about the window: its size and its position,
//! all in logical points and kept in `window.json` in the app data folder. A logical point is a
//! global screen point on macOS, the same on screens of any scale factor. No Tauri types, so
//! `cargo test` checks it without an app.

use serde_json::{json, Map, Value};
use std::fs;
use std::io::Write;
use std::path::Path;

pub const FILE: &str = "window.json";
pub const DEFAULT_WIDTH: f64 = 480.0;
pub const DEFAULT_HEIGHT: f64 = 820.0;
pub const MIN_WIDTH: f64 = 380.0;
/// Enough for the header and the week bar to stay visible; a window dragged to a sliver would be
/// stored and open practically invisible.
pub const MIN_HEIGHT: f64 = 360.0;
/// Temporary file of a write, in the folder of the file it replaces (same volume, so the rename is atomic).
pub const TEMP: &str = "window.json.tmp";
/// Distance in points from the screen edge when the window goes under the symbol.
pub const PLACE_MARGIN: f64 = 8.0;
/// Quiet time after the last resize or move before the file is written.
pub const DEBOUNCE_MS: u64 = 500;
/// How long the shell waits for the interface to restore the window before it shows it itself.
pub const FALLBACK_MS: u64 = 3000;
/// How long the first show waits for the menu bar item to get its place, at most.
pub const SYMBOL_WAIT_MS: u64 = 1000;
/// Sizes and positions closer than this (rounding between physical and logical) count as equal.
const TOLERANCE: f64 = 1.0;
/// Share of the window that has to lie on a screen for it to be pulled onto that screen.
pub const MIN_SHARE: f64 = 0.5;

/// Width and height in logical points.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Size {
    pub width: f64,
    pub height: f64,
}

impl Size {
    pub fn new(width: f64, height: f64) -> Self {
        Size { width, height }
    }
    pub const DEFAULT: Size = Size { width: DEFAULT_WIDTH, height: DEFAULT_HEIGHT };
}

/// Top left corner in logical points.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Pos {
    pub x: f64,
    pub y: f64,
}

/// A rectangle in logical points: a window, or the usable area of a screen.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

impl Rect {
    pub fn new(x: f64, y: f64, width: f64, height: f64) -> Self {
        Rect { x, y, width, height }
    }

    /// The one place where pixels become points: `scale` is the factor of the screen the pixels
    /// belong to (tao reports a screen's position and size as points times its own factor).
    pub fn from_physical(x: f64, y: f64, width: f64, height: f64, scale: f64) -> Self {
        Rect { x: x / scale, y: y / scale, width: width / scale, height: height / scale }
    }

    pub fn pos(&self) -> Pos {
        Pos { x: self.x, y: self.y }
    }

    pub fn size(&self) -> Size {
        Size { width: self.width, height: self.height }
    }

    /// Equal within the rounding between pixels and points.
    pub fn near(&self, other: &Rect) -> bool {
        [self.x - other.x, self.y - other.y, self.width - other.width, self.height - other.height]
            .iter()
            .all(|d| d.abs() < TOLERANCE)
    }

    /// Whether the point lies inside; the right and bottom edges are outside.
    pub fn contains(&self, x: f64, y: f64) -> bool {
        x >= self.x && x < self.x + self.width && y >= self.y && y < self.y + self.height
    }

    fn overlap(&self, other: &Rect) -> f64 {
        let w = (self.x + self.width).min(other.x + other.width) - self.x.max(other.x);
        let h = (self.y + self.height).min(other.y + other.height) - self.y.max(other.y);
        if w > 0.0 && h > 0.0 { w * h } else { 0.0 }
    }
}

/// What to write: whatever is set, the rest of the file stays.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct Change {
    pub size: Option<Size>,
    pub position: Option<Pos>,
}

#[cfg(test)]
impl Change {
    pub fn of_size(size: Size) -> Self {
        Change { size: Some(size), position: None }
    }
    pub fn of_position(position: Pos) -> Self {
        Change { size: None, position: Some(position) }
    }
}

fn valid(v: Option<&Value>) -> Option<f64> {
    v.and_then(Value::as_f64).filter(|n| n.is_finite() && *n > 0.0)
}

fn finite(v: Option<&Value>) -> Option<f64> {
    v.and_then(Value::as_f64).filter(|n| n.is_finite())
}

fn read_map(dir: &Path) -> Option<Map<String, Value>> {
    match serde_json::from_str::<Value>(&fs::read_to_string(dir.join(FILE)).ok()?).ok()? {
        Value::Object(map) => Some(map),
        _ => None,
    }
}

fn size_in(map: &Map<String, Value>) -> Size {
    match (valid(map.get("width")), valid(map.get("height"))) {
        (Some(width), Some(height)) => Size { width, height },
        _ => Size::DEFAULT,
    }
}

/// The remembered size; a missing or damaged file, or one without a usable size, gives the default.
pub fn read(dir: &Path) -> Size {
    read_map(dir).map_or(Size::DEFAULT, |map| size_in(&map))
}

/// The remembered window, only when the file holds a position. A file with the size alone is
/// valid and has none; the window then opens under the symbol.
pub fn read_rect(dir: &Path) -> Option<Rect> {
    let map = read_map(dir)?;
    let (x, y) = (finite(map.get("x"))?, finite(map.get("y"))?);
    let size = size_in(&map);
    Some(Rect { x, y, width: size.width, height: size.height })
}

/// Writes what `change` holds and leaves every other key of the file standing. The new content goes
/// to a temporary file that then replaces the old one, so a crash mid-write leaves the old file
/// whole instead of an empty one. Callers that can write at the same time hold one lock around the
/// call: reading and writing back is not safe against a second writer.
pub fn write(dir: &Path, change: &Change) -> Result<(), String> {
    let mut map = read_map(dir).unwrap_or_default();
    if let Some(size) = change.size {
        map.insert("width".into(), json!(size.width));
        map.insert("height".into(), json!(size.height));
    }
    if let Some(pos) = change.position {
        map.insert("x".into(), json!(pos.x));
        map.insert("y".into(), json!(pos.y));
    }
    fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let temp = dir.join(TEMP);
    let result = (|| {
        let mut file = fs::File::create(&temp)?;
        file.write_all(Value::Object(map).to_string().as_bytes())?;
        file.sync_all()?;
        fs::rename(&temp, dir.join(FILE))
    })();
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result.map_err(|e| e.to_string())
}

/// The size kept inside the usable area of the screen, but never below the minimum. The height
/// minimum gives way to a screen that is lower than it.
pub fn fit(size: Size, work_area: Size) -> Size {
    Size {
        width: size.width.min(work_area.width).max(MIN_WIDTH),
        height: size.height.max(MIN_HEIGHT).min(work_area.height),
    }
}

/// Where a remembered window opens.
#[derive(Debug, PartialEq)]
pub enum Placement {
    /// On a screen: where it was remembered, or, if that place cannot be reached any more,
    /// pushed into the usable area of the screen it mostly lay on. Limited to that area in size.
    Placed(Rect),
    /// On no screen to the extent of `MIN_SHARE` (a screen was unplugged, the layout changed):
    /// the shell places it under the symbol.
    Fallback,
}

/// A screen in points: its full frame and its usable area (what the system leaves free of the
/// menu bar and the Dock).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Screen {
    pub frame: Rect,
    pub work: Rect,
}

/// The least a menu bar is ever high: `NSStatusBar.system.thickness`, measured 22 points on a
/// MacBook with a notch (whose menu bar is 43 points high, so this floor alone is not enough
/// there; `MenuBars` learns the real height).
pub const MENU_BAR_MIN: f64 = 22.0;
/// How much of the window's width stays on its screen, so the top strip can still be grabbed.
pub const GRAB_WIDTH: f64 = 80.0;
/// How much of the window's height stays above the bottom edge of its screen.
pub const GRAB_HEIGHT: f64 = 40.0;

/// The tallest menu bar seen on each screen. The usable area reported at the moment of a
/// placement can lack the menu bar (the screen of another Space, a full-screen window), and then
/// its top edge is the screen's edge; what was seen while the bar was there stays true.
#[derive(Default)]
pub struct MenuBars {
    seen: Vec<(Rect, f64)>,
}

impl MenuBars {
    /// Takes in what a screen reports now: its usable area starts below the menu bar by this much.
    pub fn observe(&mut self, screen: &Screen) {
        let inset = screen.work.y - screen.frame.y;
        match self.seen.iter_mut().find(|(f, _)| f.near(&screen.frame)) {
            Some((_, h)) => *h = h.max(inset),
            None => self.seen.push((screen.frame, inset)),
        }
    }

    fn height(&self, frame: &Rect) -> f64 {
        let seen = self.seen.iter().find(|(f, _)| f.near(frame)).map_or(0.0, |(_, h)| *h);
        seen.max(MENU_BAR_MIN)
    }
}

/// Moves a window rectangle (points) to where it can still be moved by hand: its top edge not
/// above the bottom of the menu bar of the screen it lies on (the one with the largest overlap,
/// else the first), at least `GRAB_WIDTH` of it inside the screen sideways, and its top edge
/// `GRAB_HEIGHT` above the bottom of the screen at the lowest. Idempotent. Every placement the
/// shell makes goes through here.
pub fn keep_reachable(r: Rect, screens: &[Screen], bars: &MenuBars) -> Rect {
    let Some(first) = screens.first() else { return r };
    let screen = screen_of(r, screens).unwrap_or(first);
    let f = screen.frame;
    let top = screen.work.y.max(f.y + bars.height(&f));
    let grab = GRAB_WIDTH.min(r.width);
    let x = r.x.max(f.x + grab - r.width).min(f.x + f.width - grab);
    let y = r.y.min(f.y + f.height - GRAB_HEIGHT).max(top);
    Rect { x, y, ..r }
}

/// The screen whose frame the rectangle overlaps most; None when it lies on none.
fn screen_of(r: Rect, screens: &[Screen]) -> Option<&Screen> {
    screens
        .iter()
        .map(|s| (s, r.overlap(&s.frame)))
        .filter(|(_, o)| *o > 0.0)
        .max_by(|a, b| a.1.total_cmp(&b.1))
        .map(|(s, _)| s)
}

/// Decides where a remembered window opens (all in points). Without a remembered place the window
/// always goes under the symbol (at the start and at every later showing), until the user has
/// moved it. Its size is limited to the usable area of the screen it lies on. A window that
/// lies on a screen and that `keep_reachable` leaves where it is opens exactly there, also when
/// it hangs over the Dock or an edge: the place the user chose is kept. Otherwise (screen gone,
/// place out of reach) it is pushed into the usable area of the screen with the largest overlap
/// if at least `MIN_SHARE` of it lies there, else it goes the way of the symbol. Never touches
/// the file, so the remembered position comes back when the screen does.
pub fn decide(remembered: Option<Rect>, screens: &[Screen], bars: &MenuBars) -> Placement {
    let Some(remembered) = remembered else { return Placement::Fallback };
    if let Some(screen) = screen_of(remembered, screens) {
        let size = fit(remembered.size(), screen.work.size());
        let kept = Rect { width: size.width, height: size.height, ..remembered };
        if keep_reachable(kept, screens, bars).near(&kept) {
            return Placement::Placed(kept);
        }
    }
    let best = screens
        .iter()
        .map(|s| (&s.work, remembered.overlap(&s.work)))
        .filter(|(_, o)| *o > 0.0)
        .max_by(|a, b| a.1.total_cmp(&b.1));
    let Some((area, overlap)) = best else { return Placement::Fallback };
    if overlap / (remembered.width * remembered.height) < MIN_SHARE {
        return Placement::Fallback;
    }
    let size = fit(remembered.size(), Size::new(area.width, area.height));
    let x = remembered.x.min(area.x + area.width - size.width).max(area.x);
    let y = remembered.y.min(area.y + area.height - size.height).max(area.y);
    Placement::Placed(Rect { x, y, width: size.width, height: size.height })
}

fn close(a: f64, b: f64) -> bool {
    (a - b).abs() < TOLERANCE
}

/// What the shell does with a resize or move event.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Verdict {
    /// The one the shell caused itself and waited for.
    Own,
    /// The user's: remember it.
    Record,
    /// Not to be remembered (before the restore).
    Skip,
}

/// The size and position the shell set itself and still waits to see come back as an event, so
/// that its own events do not overwrite what is remembered (a size shrunk to a small screen would
/// replace the remembered one). A value is used up by the event that fits it. An event that does
/// not fit leaves it standing: resizing a window moves its top left corner first, and that
/// intermediate move comes before the one to the target.
#[derive(Default)]
pub struct Applied {
    size: Option<Size>,
    pos: Option<Pos>,
}

impl Applied {
    pub fn set_size(&mut self, size: Size) {
        self.size = Some(size);
    }

    pub fn set_pos(&mut self, pos: Pos) {
        self.pos = Some(pos);
    }

    /// Only after the restore is a size the user's (before it the window still has the size of the
    /// config, which would overwrite the remembered one).
    pub fn resize(&mut self, restored: bool, size: Size) -> Verdict {
        if self.size.is_some_and(|a| close(a.width, size.width) && close(a.height, size.height)) {
            self.size = None;
            Verdict::Own
        } else if restored {
            Verdict::Record
        } else {
            Verdict::Skip
        }
    }

    /// As for a size: after the restore, every move that is not the shell's own is the user's.
    pub fn moved(&mut self, restored: bool, pos: Pos) -> Verdict {
        if self.pos.is_some_and(|a| close(a.x, pos.x) && close(a.y, pos.y)) {
            self.pos = None;
            Verdict::Own
        } else if restored {
            Verdict::Record
        } else {
            Verdict::Skip
        }
    }
}

/// The screen the tray symbol is on, as an index into `screens` (the full area in pixels with the
/// factor of that screen). tray-icon gives the symbol as global points times the factor of its own
/// status window and does not say which screen that is, so each screen tries its factor, and the
/// ones whose points then contain the symbol's centre are candidates. With one, it is the screen.
/// With several (screens of different factor, the same pixel value fits more than one), the cursor
/// decides: `cursor_x` is the pointer's x in points (tao divides the global point by the factor of
/// the main screen, so it can be turned back unambiguously) read while it was on the symbol, that
/// is at a click; the candidate whose points for the symbol contain it is the screen. Only x is
/// used: it is the same in tao's and the screen's coordinates, y is flipped against the height of
/// the main display. No cursor, or none or several matches: unknown, `None`.
pub fn screen_of_symbol(symbol: Rect, cursor_x: Option<f64>, screens: &[(Rect, f64)]) -> Option<usize> {
    let candidates = screens_holding(symbol, screens);
    match candidates.as_slice() {
        [only] => Some(*only),
        [] => None,
        several => {
            let cx = cursor_x?;
            let under_cursor: Vec<usize> = several
                .iter()
                .copied()
                .filter(|&i| {
                    let scale = screens[i].1;
                    cx >= symbol.x / scale && cx < (symbol.x + symbol.width) / scale
                })
                .collect();
            match under_cursor.as_slice() {
                [one] => Some(*one),
                _ => None,
            }
        }
    }
}

/// Every screen whose points, read with its own factor, contain the centre of the symbol.
fn screens_holding(symbol: Rect, screens: &[(Rect, f64)]) -> Vec<usize> {
    (0..screens.len())
        .filter(|&i| {
            let (area, scale) = screens[i];
            let at = Rect::from_physical(symbol.x + symbol.width / 2.0, symbol.y + symbol.height / 2.0, 0.0, 0.0, scale);
            Rect::from_physical(area.x, area.y, area.width, area.height, scale).contains(at.x, at.y)
        })
        .collect()
}

/// True when the symbol has its place: it lies on at least one screen, whichever the pointer would
/// pick, and is not the origin of a status item the system has not placed yet. That origin is the top
/// left corner of the window at (0, -height) of the main screen, so x is the main screen's left edge
/// and y its bottom edge (tray-icon flips y against the main display's height); it lies on a screen
/// when one sits below the main one. The main screen is the one at the origin.
pub fn symbol_on_screen(symbol: Rect, screens: &[(Rect, f64)]) -> bool {
    let fresh = screens.iter().map(|(f, _)| f).find(|f| f.x.abs() <= TOLERANCE && f.y.abs() <= TOLERANCE).is_some_and(|main| {
        (symbol.x - main.x).abs() <= TOLERANCE && (symbol.y - (main.y + main.height)).abs() <= TOLERANCE
    });
    !fresh && !screens_holding(symbol, screens).is_empty()
}

/// True while the first show should still wait for the symbol to get its place.
pub fn symbol_wait_due(elapsed_ms: u64, on_screen: bool) -> bool {
    !on_screen && elapsed_ms < SYMBOL_WAIT_MS
}

/// True when the shell has to show the window itself: no restore came in time.
pub fn fallback_due(elapsed_ms: u64, restored: bool) -> bool {
    !restored && elapsed_ms >= FALLBACK_MS
}

/// What the timer thread does next.
#[derive(Debug, PartialEq)]
pub enum Poll {
    /// Nothing is waiting; the timer ends.
    Idle,
    /// Not quiet long enough: look again after this many milliseconds.
    Wait(u64),
    /// Quiet long enough: write this; the timer ends.
    Due(Change),
}

/// Collects resizes and moves so that a drag writes once. Time is a parameter (milliseconds on any
/// clock).
#[derive(Default)]
pub struct Debounce {
    pending: Option<(Change, u64)>,
    timer_running: bool,
}

impl Debounce {
    /// Notes the latest size. True when the caller has to start the timer (none is running).
    pub fn push_size(&mut self, size: Size, now_ms: u64) -> bool {
        self.push(now_ms, |c| c.size = Some(size))
    }

    /// Notes the latest position, same contract.
    pub fn push_position(&mut self, pos: Pos, now_ms: u64) -> bool {
        self.push(now_ms, |c| c.position = Some(pos))
    }

    fn push(&mut self, now_ms: u64, set: impl FnOnce(&mut Change)) -> bool {
        let mut change = self.pending.map(|(c, _)| c).unwrap_or_default();
        set(&mut change);
        self.pending = Some((change, now_ms));
        !std::mem::replace(&mut self.timer_running, true)
    }

    /// A move of the shell itself may have been preceded by an intermediate one (resizing moves the
    /// top left corner); the last own move says where the window really is, so what was noted
    /// before it is not the user's.
    pub fn drop_position(&mut self) {
        if let Some((change, last)) = self.pending {
            let change = Change { position: None, ..change };
            self.pending = (change != Change::default()).then_some((change, last));
        }
    }

    /// Hands out what is waiting right now and forgets it, so the timer finds nothing to write
    /// afterwards. For the moments that cannot wait for the quiet time: the app quits, or the
    /// window is placed from the file and would otherwise be put back where the file still says.
    pub fn take(&mut self) -> Option<Change> {
        self.pending.take().map(|(change, _)| change)
    }

    pub fn poll(&mut self, now_ms: u64) -> Poll {
        let Some((change, last)) = self.pending else {
            self.timer_running = false;
            return Poll::Idle;
        };
        let due_at = last + DEBOUNCE_MS;
        if now_ms >= due_at {
            self.pending = None;
            self.timer_running = false;
            Poll::Due(change)
        } else {
            Poll::Wait(due_at - now_ms)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> std::path::PathBuf {
        let p = std::env::temp_dir().join(format!("tt-windowstate-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&p);
        p
    }

    fn put(dir: &Path, text: &str) {
        fs::create_dir_all(dir).unwrap();
        fs::write(dir.join(FILE), text).unwrap();
    }

    #[test]
    fn missing_file_gives_the_default() {
        assert_eq!(read(&scratch("missing")), Size::DEFAULT);
    }

    #[test]
    fn damaged_or_unusable_files_give_the_default() {
        for (i, text) in ["", "{", "[]", "null", "{}", r#"{"width":600}"#, r#"{"width":"a","height":700}"#,
            r#"{"width":-1,"height":700}"#, r#"{"width":600,"height":0}"#].iter().enumerate() {
            let dir = scratch(&format!("bad{i}"));
            put(&dir, text);
            assert_eq!(read(&dir), Size::DEFAULT, "{text}");
        }
    }

    #[test]
    fn a_file_with_only_the_size_is_valid() {
        let dir = scratch("only-size");
        put(&dir, r#"{"width":600,"height":700}"#);
        assert_eq!(read(&dir), Size::new(600.0, 700.0));
    }

    #[test]
    fn a_file_with_a_position_reads_its_size() {
        let dir = scratch("with-position");
        put(&dir, r#"{"x":10,"y":20,"width":600,"height":700}"#);
        assert_eq!(read(&dir), Size::new(600.0, 700.0));
    }

    #[test]
    fn writing_creates_the_folder_and_reads_back() {
        let dir = scratch("create").join("nested");
        write(&dir, &Change::of_size(Size::new(555.5, 666.0))).unwrap();
        assert_eq!(read(&dir), Size::new(555.5, 666.0));
    }

    #[test]
    fn writing_leaves_a_stored_position_standing() {
        let dir = scratch("merge");
        put(&dir, r#"{"x":10,"y":-20.5,"width":600,"height":700}"#);
        write(&dir, &Change::of_size(Size::new(610.0, 710.0))).unwrap();
        let v: Value = serde_json::from_str(&fs::read_to_string(dir.join(FILE)).unwrap()).unwrap();
        assert_eq!(v["x"], json!(10));
        assert_eq!(v["y"], json!(-20.5));
        assert_eq!(v["width"], json!(610.0));
        assert_eq!(v["height"], json!(710.0));
    }

    #[test]
    fn writing_over_a_damaged_file_starts_afresh() {
        let dir = scratch("heal");
        put(&dir, "{");
        write(&dir, &Change::of_size(Size::new(600.0, 700.0))).unwrap();
        assert_eq!(read(&dir), Size::new(600.0, 700.0));
    }

    const SCREEN: Size = Size { width: 1400.0, height: 780.0 };

    #[test]
    fn a_size_inside_the_screen_stays() {
        assert_eq!(fit(Size::new(600.0, 700.0), SCREEN), Size::new(600.0, 700.0));
    }

    #[test]
    fn a_size_larger_than_the_screen_shrinks_to_it() {
        assert_eq!(fit(Size::new(2000.0, DEFAULT_HEIGHT), SCREEN), Size::new(1400.0, 780.0));
    }

    #[test]
    fn never_lower_than_the_minimum_but_never_beyond_the_screen() {
        assert_eq!(fit(Size::new(500.0, 3.0), Size::new(1440.0, 800.0)).height, MIN_HEIGHT);
        assert_eq!(fit(Size::new(500.0, 500.0), Size::new(1440.0, 300.0)).height, 300.0, "a low screen wins");
    }

    #[test]
    fn never_narrower_than_the_minimum() {
        assert_eq!(fit(Size::new(100.0, 700.0), SCREEN).width, MIN_WIDTH);
        assert_eq!(fit(Size::new(600.0, 700.0), Size::new(200.0, 700.0)).width, MIN_WIDTH);
    }

    #[test]
    fn the_size_the_shell_set_is_recognised_within_rounding_and_used_up_once() {
        let mut a = Applied::default();
        a.set_size(Size::new(480.0, 780.0));
        assert_eq!(a.resize(true, Size::new(480.4, 779.6)), Verdict::Own);
        assert_eq!(a.resize(true, Size::new(480.0, 780.0)), Verdict::Record, "used up: now it is the user's");
        assert_eq!(Applied::default().resize(true, Size::new(480.0, 780.0)), Verdict::Record);
    }

    #[test]
    fn only_a_resize_of_the_user_after_the_restore_is_recorded() {
        let user = Size::new(600.0, 700.0);
        let mut a = Applied::default();
        assert_eq!(a.resize(false, user), Verdict::Skip, "before the restore the size is the config's");
        a.set_size(Size::new(480.0, 780.0));
        assert_eq!(a.resize(false, user), Verdict::Skip);
        assert_eq!(a.resize(true, user), Verdict::Record);
        assert_eq!(a.resize(true, Size::new(480.0, 780.0)), Verdict::Own, "an event that does not fit leaves the value standing");
    }

    #[test]
    fn the_fallback_waits_for_the_time_and_for_the_restore() {
        assert!(!fallback_due(FALLBACK_MS - 1, false));
        assert!(fallback_due(FALLBACK_MS, false));
        assert!(fallback_due(FALLBACK_MS + 1, false));
        assert!(!fallback_due(FALLBACK_MS * 2, true));
    }

    fn sized(width: f64) -> Change {
        Change::of_size(Size::new(width, 800.0))
    }

    #[test]
    fn many_resizes_within_the_quiet_time_give_one_write() {
        let mut d = Debounce::default();
        assert!(d.push_size(Size::new(500.0, 800.0), 0), "the first push starts the timer");
        for (i, t) in [100u64, 200, 300, 400].iter().enumerate() {
            assert!(!d.push_size(Size::new(510.0 + i as f64, 800.0), *t), "a timer is running already");
        }
        // 100 ms after the last push: not due yet, the wait counts from the last push.
        assert_eq!(d.poll(500), Poll::Wait(DEBOUNCE_MS - 100));
        let due = d.poll(400 + DEBOUNCE_MS);
        assert_eq!(due, Poll::Due(sized(513.0)), "the latest size, once");
        assert_eq!(d.poll(400 + DEBOUNCE_MS + 1), Poll::Idle, "nothing left to write");
    }

    #[test]
    fn a_resize_after_the_write_starts_a_new_timer() {
        let mut d = Debounce::default();
        d.push_size(Size::new(500.0, 800.0), 0);
        assert_eq!(d.poll(DEBOUNCE_MS), Poll::Due(sized(500.0)));
        assert!(d.push_size(Size::new(520.0, 800.0), 2000));
    }

    // ---- position

    const P: Pos = Pos { x: 30.0, y: 40.0 };

    #[test]
    fn a_move_and_a_resize_in_one_quiet_period_write_together_once() {
        let mut d = Debounce::default();
        assert!(d.push_position(P, 0));
        assert!(!d.push_size(Size::new(500.0, 800.0), 100));
        assert!(!d.push_position(Pos { x: 31.0, y: 41.0 }, 200));
        assert_eq!(
            d.poll(200 + DEBOUNCE_MS),
            Poll::Due(Change { size: Some(Size::new(500.0, 800.0)), position: Some(Pos { x: 31.0, y: 41.0 }) })
        );
        assert_eq!(d.poll(2000), Poll::Idle);
    }

    #[test]
    fn a_move_of_the_shell_after_a_recorded_one_cancels_the_pending_position() {
        let mut d = Debounce::default();
        d.push_position(P, 0);
        d.push_size(Size::new(500.0, 800.0), 10);
        d.drop_position();
        assert_eq!(d.poll(10 + DEBOUNCE_MS), Poll::Due(sized(500.0)), "the size stays, the position is gone");
        d.push_position(P, 2000);
        d.drop_position();
        assert_eq!(d.poll(3000), Poll::Idle, "nothing is left to write");
    }

    #[test]
    fn writing_a_position_keeps_the_size_and_a_size_keeps_the_position() {
        let dir = scratch("both");
        write(&dir, &Change { size: Some(Size::new(600.0, 700.0)), position: Some(Pos { x: -1500.5, y: 12.0 }) }).unwrap();
        assert_eq!(read_rect(&dir), Some(Rect::new(-1500.5, 12.0, 600.0, 700.0)));
        write(&dir, &Change { size: None, position: Some(Pos { x: 5.0, y: 6.0 }) }).unwrap();
        assert_eq!(read_rect(&dir), Some(Rect::new(5.0, 6.0, 600.0, 700.0)));
        write(&dir, &Change::of_size(Size::new(610.0, 710.0))).unwrap();
        assert_eq!(read_rect(&dir), Some(Rect::new(5.0, 6.0, 610.0, 710.0)));
    }

    #[test]
    fn a_position_without_a_size_reads_with_the_default_size() {
        let dir = scratch("pos-only");
        put(&dir, r#"{"x":1,"y":-2}"#);
        assert_eq!(read_rect(&dir), Some(Rect::new(1.0, -2.0, DEFAULT_WIDTH, DEFAULT_HEIGHT)));
    }

    #[test]
    fn a_file_without_a_usable_position_has_no_rect() {
        for (i, text) in [r#"{"width":600,"height":700}"#, r#"{"x":1,"width":600,"height":700}"#,
            r#"{"x":"a","y":2,"width":600,"height":700}"#, "{", ""].iter().enumerate() {
            let dir = scratch(&format!("norect{i}"));
            put(&dir, text);
            assert_eq!(read_rect(&dir), None, "{text}");
        }
    }

    #[test]
    fn a_move_of_the_user_reaches_the_file_and_the_shells_own_does_not() {
        let dir = scratch("user-move");
        put(&dir, r#"{"width":600,"height":700}"#);
        let mut a = Applied::default();
        let mut d = Debounce::default();
        let own = Pos { x: 10.0, y: 20.0 };
        a.set_pos(own);
        assert_eq!(a.moved(true, own), Verdict::Own, "the shell's own place is not written");
        let user = Pos { x: 900.0, y: 30.0 };
        if a.moved(true, user) == Verdict::Record {
            d.push_position(user, 0);
        }
        let Poll::Due(change) = d.poll(DEBOUNCE_MS) else { panic!("a position is due") };
        write(&dir, &change).unwrap();
        assert_eq!(read_rect(&dir), Some(Rect::new(900.0, 30.0, 600.0, 700.0)));
    }

    #[test]
    fn only_a_move_of_the_user_after_the_restore_is_recorded() {
        let at = Pos { x: 100.0, y: 50.0 };
        let user = Pos { x: 300.0, y: 80.0 };
        let mut a = Applied::default();
        a.set_pos(at);
        assert_eq!(a.moved(true, user), Verdict::Record);
        assert_eq!(Applied::default().moved(false, user), Verdict::Skip, "before the restore the position is the config's");
        assert_eq!(a.moved(true, Pos { x: 102.0, y: 50.0 }), Verdict::Record, "outside the rounding");
        assert_eq!(a.moved(true, Pos { x: 100.4, y: 49.6 }), Verdict::Own);
        assert_eq!(a.moved(true, at), Verdict::Record, "used up");
    }

    #[test]
    fn an_intermediate_move_of_a_resize_is_not_the_users_and_does_not_use_up_the_own_one() {
        // Resizing moves the top left corner first; the move to the target follows.
        let target = Pos { x: 100.0, y: 50.0 };
        let middle = Pos { x: 100.0, y: 130.0 };
        let user = Pos { x: 400.0, y: 90.0 };
        let mut a = Applied::default();
        let mut d = Debounce::default();
        a.set_pos(target);
        if a.moved(true, middle) == Verdict::Record {
            d.push_position(middle, 0);
        }
        match a.moved(true, target) {
            Verdict::Own => d.drop_position(),
            other => panic!("the shell's own move was taken for {other:?}"),
        }
        assert_eq!(d.poll(DEBOUNCE_MS), Poll::Idle, "nothing of the shell reaches the file");
        assert_eq!(a.moved(true, user), Verdict::Record, "a real move afterwards is still the user's");
    }

    #[test]
    fn the_symbol_sits_on_the_screen_whose_factor_turns_its_pixels_into_points_inside_it() {
        // Left a retina screen (2880x1800 px = 1440x900 points, left of the origin), right the
        // main one at factor 1 (1920x1080 points). A symbol at 2 * 1000 px belongs to the first,
        // one at 1700 px to the second: the same pixel value means different points.
        let left = (Rect::new(-2880.0, 0.0, 2880.0, 1800.0), 2.0);
        let main = (Rect::new(0.0, 0.0, 1920.0, 1080.0), 1.0);
        let screens = [left, main];
        let symbol = |x: f64| Rect::new(x, 0.0, 60.0, 50.0);
        assert_eq!(screen_of_symbol(symbol(-2000.0), None, &screens), Some(0));
        assert_eq!(screen_of_symbol(symbol(1700.0), None, &screens), Some(1));
        assert_eq!(screen_of_symbol(symbol(9000.0), None, &screens), None);
    }

    /// Main 1512x982 points at factor 2 at the origin, an external 1920x1080 at factor 1 right of it.
    fn mixed() -> [(Rect, f64); 2] {
        [(Rect::new(0.0, 0.0, 3024.0, 1964.0), 2.0), (Rect::new(1512.0, 0.0, 1920.0, 1080.0), 1.0)]
    }

    #[test]
    fn a_pixel_value_that_fits_two_screens_is_decided_by_the_cursor_in_points() {
        let symbol = |x: f64| Rect::new(x, 0.0, 30.0, 24.0);
        for order in [[0usize, 1], [1, 0]] {
            let all = mixed();
            let screens = [all[order[0]], all[order[1]]];
            let idx = |main: bool| order.iter().position(|&o| (o == 0) == main);
            // On the external screen at point 2500: 2500 px, which the main screen reads as 1250.
            assert_eq!(screen_of_symbol(symbol(2500.0), Some(2510.0), &screens), idx(false));
            // On the main screen at point 1500 (3000 px): the external reads 3000 as inside as well.
            assert_eq!(screen_of_symbol(symbol(3000.0), Some(1510.0), &screens), idx(true));
        }
    }

    #[test]
    fn two_candidates_without_a_cursor_leave_the_symbol_unknown() {
        let symbol = Rect::new(2500.0, 0.0, 30.0, 24.0);
        assert_eq!(screen_of_symbol(symbol, None, &mixed()), None);
        assert_eq!(screen_of_symbol(symbol, Some(40.0), &mixed()), None, "a cursor off the symbol proves nothing");
    }

    #[test]
    fn one_candidate_needs_no_cursor_and_ignores_it() {
        let symbol = Rect::new(1000.0, 0.0, 30.0, 24.0);
        assert_eq!(screen_of_symbol(symbol, None, &mixed()), Some(0));
        assert_eq!(screen_of_symbol(symbol, Some(9999.0), &mixed()), Some(0));
    }

    #[test]
    fn screens_of_equal_factor_stay_unambiguous() {
        let screens = [(Rect::new(0.0, 0.0, 1920.0, 1080.0), 1.0), (Rect::new(1920.0, 0.0, 1920.0, 1080.0), 1.0)];
        assert_eq!(screen_of_symbol(Rect::new(2500.0, 0.0, 30.0, 24.0), None, &screens), Some(1));
    }

    #[test]
    fn a_symbol_at_the_origin_of_a_fresh_item_is_not_placed_yet() {
        // A fresh status item has the window origin (0, -height) of the main screen: its top left
        // corner lies on the bottom edge of the main screen. Here that is 1964 px.
        let fresh = Rect::new(0.0, 1964.0, 214.0, 84.0);
        assert!(!symbol_on_screen(fresh, &mixed()));
        assert!(symbol_on_screen(Rect::new(2744.0, 0.0, 218.0, 84.0), &mixed()), "two candidates are still on a screen");
        assert!(!symbol_on_screen(fresh, &[]));
    }

    #[test]
    fn a_screen_below_the_main_one_does_not_make_the_fresh_origin_a_place() {
        // The laptop under an external main display: the fresh origin lies inside the laptop's screen.
        let below = [(Rect::new(0.0, 0.0, 2880.0, 1800.0), 2.0), (Rect::new(0.0, 1800.0, 1920.0, 1080.0), 1.0)];
        assert!(!symbol_on_screen(Rect::new(0.0, 1800.0, 214.0, 84.0), &below));
        assert!(symbol_on_screen(Rect::new(2600.0, 0.0, 218.0, 84.0), &below), "top right of the main screen");
        assert!(symbol_on_screen(Rect::new(300.0, 1800.0, 218.0, 84.0), &below), "only the exact origin is the fresh item");
    }

    #[test]
    fn the_first_show_waits_for_the_symbol_only_until_the_limit() {
        assert!(symbol_wait_due(0, false));
        assert!(symbol_wait_due(SYMBOL_WAIT_MS - 1, false));
        assert!(!symbol_wait_due(SYMBOL_WAIT_MS, false), "then the fallback as before");
        assert!(!symbol_wait_due(0, true), "a symbol in place ends the wait at once");
    }

    #[test]
    fn writing_replaces_the_file_through_a_temporary_one_and_leaves_none_behind() {
        let dir = scratch("atomic");
        write(&dir, &Change::of_size(Size::new(600.0, 700.0))).unwrap();
        write(&dir, &Change::of_position(Pos { x: 5.0, y: 6.0 })).unwrap();
        let names: Vec<_> = fs::read_dir(&dir).unwrap().map(|e| e.unwrap().file_name()).collect();
        assert_eq!(names, [std::ffi::OsString::from(FILE)]);
    }

    #[test]
    fn a_write_that_fails_leaves_the_stored_file_as_it_was() {
        let dir = scratch("failing");
        write(&dir, &Change::of_size(Size::new(600.0, 700.0))).unwrap();
        let before = fs::read_to_string(dir.join(FILE)).unwrap();
        // A folder where the temporary file belongs makes creating it fail.
        fs::create_dir(dir.join(TEMP)).unwrap();
        assert!(write(&dir, &Change::of_size(Size::new(900.0, 800.0))).is_err());
        assert_eq!(fs::read_to_string(dir.join(FILE)).unwrap(), before);
    }

    #[test]
    fn a_pending_change_handed_out_is_not_written_again_by_the_timer() {
        let mut d = Debounce::default();
        assert!(d.take().is_none());
        assert!(d.push_size(Size::new(600.0, 700.0), 0));
        d.push_position(Pos { x: 5.0, y: 6.0 }, 100);
        let change = d.take().expect("what waits comes out at once");
        assert_eq!(change, Change { size: Some(Size::new(600.0, 700.0)), position: Some(Pos { x: 5.0, y: 6.0 }) });
        assert_eq!(d.poll(100 + DEBOUNCE_MS), Poll::Idle, "the timer finds nothing to write");
        assert!(d.take().is_none());
    }

    #[test]
    fn a_change_of_the_position_leaves_the_size_alone() {
        let dir = scratch("pos-change");
        write(&dir, &Change::of_size(Size::new(600.0, 700.0))).unwrap();
        write(&dir, &Change::of_position(Pos { x: 5.0, y: 6.0 })).unwrap();
        assert_eq!(read_rect(&dir), Some(Rect::new(5.0, 6.0, 600.0, 700.0)));
        assert_eq!(Change::of_position(Pos { x: 1.0, y: 2.0 }).size, None);
    }

    // ---- where to open

    #[test]
    fn physical_pixels_become_points_with_the_factor_of_their_own_screen() {
        // A retina screen left of the main one: its pixels are twice its points.
        assert_eq!(Rect::from_physical(-2880.0, 50.0, 2880.0, 1600.0, 2.0), Rect::new(-1440.0, 25.0, 1440.0, 800.0));
        assert_eq!(Rect::from_physical(0.0, 25.0, 1920.0, 1055.0, 1.0), Rect::new(0.0, 25.0, 1920.0, 1055.0));
    }

    const MAIN: Rect = Rect { x: 0.0, y: 25.0, width: 1440.0, height: 780.0 };
    /// Left of the main screen, so its x is negative and it starts higher.
    const LEFT: Rect = Rect { x: -1920.0, y: -100.0, width: 1920.0, height: 1055.0 };

    /// Screens from usable areas: the frame reaches 25 points above (a menu bar), so the usable
    /// area's top edge is the limit, as with a real menu bar.
    fn screens_of(areas: &[Rect]) -> Vec<Screen> {
        areas
            .iter()
            .map(|w| Screen { frame: Rect::new(w.x, w.y - 25.0, w.width, w.height + 25.0), work: *w })
            .collect()
    }

    fn decide_on(r: Option<Rect>, areas: &[Rect]) -> Placement {
        decide(r, &screens_of(areas), &MenuBars::default())
    }

    fn placed(r: Rect, areas: &[Rect]) -> Rect {
        match decide_on(Some(r), areas) {
            Placement::Placed(r) => r,
            Placement::Fallback => panic!("expected the window to be placed: {r:?}"),
        }
    }

    #[test]
    fn a_window_inside_a_screen_stays_where_it_is() {
        let r = Rect::new(900.0, 100.0, 480.0, 600.0);
        assert_eq!(placed(r, &[MAIN]), r);
    }

    #[test]
    fn a_window_over_an_edge_stays_where_the_user_put_it_while_it_can_be_reached() {
        // 820 points high on a screen of 780: only the height is limited, the top stays.
        assert_eq!(placed(Rect::new(900.0, 100.0, 480.0, 820.0), &[MAIN]), Rect::new(900.0, 100.0, 480.0, 780.0));
        // Hangs out on the right (60 points of 480 outside).
        let right = Rect::new(1020.0, 100.0, 480.0, 600.0);
        assert_eq!(placed(right, &[MAIN]), right);
        // Hangs out on the left and at the bottom.
        let corner = Rect::new(-50.0, 400.0, 480.0, 600.0);
        assert_eq!(placed(corner, &[MAIN]), corner);
        // Wider than the area: only the width is limited.
        assert_eq!(placed(Rect::new(10.0, 100.0, 2000.0, 600.0), &[MAIN]), Rect::new(10.0, 100.0, 1440.0, 600.0));
    }

    #[test]
    fn reach_is_judged_in_the_size_the_window_opens_in() {
        // Remembered on a wider screen: 100 of 2000 points lie on this one, enough to grab. Limited
        // to the 1440 of this screen, its right edge is at -460 and nothing of it is left to grab.
        let wide = Rect::new(-1900.0, 100.0, 2000.0, 600.0);
        assert_eq!(decide_on(Some(wide), &[MAIN]), Placement::Fallback);
    }

    #[test]
    fn a_window_above_the_menu_bar_is_pushed_below_it() {
        assert_eq!(placed(Rect::new(900.0, -10.0, 480.0, 600.0), &[MAIN]), Rect::new(900.0, 25.0, 480.0, 600.0));
    }

    #[test]
    fn out_of_reach_exactly_half_on_the_screen_is_enough_less_is_not() {
        // The top edge above the menu bar: 300 of 600 points lie on the usable area.
        assert!(matches!(decide_on(Some(Rect::new(100.0, -275.0, 480.0, 600.0)), &[MAIN]), Placement::Placed(_)));
        assert_eq!(decide_on(Some(Rect::new(100.0, -276.0, 480.0, 600.0)), &[MAIN]), Placement::Fallback);
    }

    #[test]
    fn a_window_over_the_dock_stays_where_it_is() {
        // Measured screen of 1243 points, the Dock below 1143; the window reaches down to 1193.
        let bars = MenuBars::default();
        let r = Rect::new(1397.0, 96.0, 480.0, 1097.0);
        assert_eq!(decide(Some(r), &[measured(43.0, 1100.0)], &bars), Placement::Placed(r));
    }

    #[test]
    fn a_window_pulled_far_down_stays_while_its_strip_can_be_grabbed() {
        // Only 43 of 600 points lie on the screen, far less than half, and none on the usable area.
        let bars = MenuBars::default();
        let screens = [measured(43.0, 1100.0)];
        let low = Rect::new(500.0, 1200.0, 480.0, 600.0);
        assert_eq!(decide(Some(low), &screens, &bars), Placement::Placed(low));
        // Lower than the strip allows: out of reach, and then the half rule decides.
        assert_eq!(decide(Some(Rect::new(500.0, 1210.0, 480.0, 600.0)), &screens, &bars), Placement::Fallback);
    }

    #[test]
    fn a_window_remembered_on_a_screen_that_is_gone_goes_the_way_of_the_symbol() {
        assert_eq!(decide_on(Some(Rect::new(-1700.0, 100.0, 480.0, 600.0)), &[MAIN]), Placement::Fallback);
    }

    #[test]
    fn without_a_remembered_place_the_window_goes_under_the_symbol_every_time() {
        assert_eq!(decide_on(None, &[MAIN]), Placement::Fallback);
        assert_eq!(decide_on(None, &[]), Placement::Fallback);
        let saved = Rect::new(100.0, 100.0, 480.0, 600.0);
        assert!(matches!(decide_on(Some(saved), &[MAIN]), Placement::Placed(_)));
    }

    #[test]
    fn a_window_on_no_screen_goes_the_way_of_the_symbol() {
        assert_eq!(decide_on(Some(Rect::new(5000.0, 100.0, 480.0, 600.0)), &[MAIN, LEFT]), Placement::Fallback);
        assert_eq!(decide_on(Some(Rect::new(100.0, 100.0, 480.0, 600.0)), &[]), Placement::Fallback, "no screen at all");
    }

    #[test]
    fn the_screen_with_the_largest_overlap_is_the_target() {
        // Too high for both screens: 300 points left of the main screen, 180 on it. The left
        // screen wins and takes it whole, below its own top edge.
        let r = placed(Rect::new(-300.0, -110.0, 480.0, 600.0), &[MAIN, LEFT]);
        assert_eq!(r, Rect::new(-480.0, -100.0, 480.0, 600.0));
        // The other way round: the main screen, below its menu bar.
        let r = placed(Rect::new(-180.0, -80.0, 480.0, 600.0), &[MAIN, LEFT]);
        assert_eq!(r, Rect::new(0.0, 25.0, 480.0, 600.0));
        // The order of the list does not matter.
        assert_eq!(placed(Rect::new(-300.0, -110.0, 480.0, 600.0), &[LEFT, MAIN]), r_left());
    }

    fn r_left() -> Rect {
        Rect::new(-480.0, -100.0, 480.0, 600.0)
    }

    #[test]
    fn a_window_on_a_screen_with_negative_coordinates_stays_there() {
        let r = Rect::new(-1700.0, -50.0, 480.0, 820.0);
        assert_eq!(placed(r, &[MAIN, LEFT]), r);
        // Too high for that screen: pushed down to its top edge, which is above the main one.
        assert_eq!(placed(Rect::new(-1700.0, -300.0, 480.0, 820.0), &[MAIN, LEFT]), Rect::new(-1700.0, -100.0, 480.0, 820.0));
    }

    #[test]
    fn screens_of_different_scale_decide_in_points() {
        // The left screen is a retina one (factor 2) and the main one a plain one (factor 1); both
        // come in as points, taken with the factor of their own screen.
        let left = Rect::from_physical(-2880.0, 50.0, 2880.0, 1600.0, 2.0);
        let main = Rect::from_physical(0.0, 25.0, 1920.0, 1055.0, 1.0);
        assert_eq!(placed(Rect::new(-1000.0, 100.0, 480.0, 820.0), &[main, left]), Rect::new(-1000.0, 100.0, 480.0, 800.0));
        assert_eq!(placed(Rect::new(-1000.0, -10.0, 480.0, 600.0), &[main, left]), Rect::new(-1000.0, 25.0, 480.0, 600.0));
        assert_eq!(placed(Rect::new(1500.0, 100.0, 480.0, 820.0), &[main, left]), Rect::new(1500.0, 100.0, 480.0, 820.0));
    }

    #[test]
    fn deciding_never_changes_the_file() {
        let dir = scratch("decide");
        let text = r#"{"x":5000,"y":100,"width":480,"height":600}"#;
        put(&dir, text);
        let rect = read_rect(&dir).unwrap();
        assert_eq!(decide_on(Some(rect), &[MAIN, LEFT]), Placement::Fallback);
        assert_eq!(fs::read_to_string(dir.join(FILE)).unwrap(), text, "the screen may come back");
        put(&dir, r#"{"x":1200,"y":100,"width":480,"height":700}"#);
        let before = fs::read_to_string(dir.join(FILE)).unwrap();
        assert!(matches!(decide_on(Some(read_rect(&dir).unwrap()), &[MAIN]), Placement::Placed(_)));
        assert_eq!(fs::read_to_string(dir.join(FILE)).unwrap(), before);
    }

    #[test]
    fn a_window_that_already_sits_there_needs_no_move() {
        let r = Rect::new(10.0, 20.0, 480.0, 600.0);
        assert!(r.near(&Rect::new(10.4, 19.6, 480.3, 600.0)));
        assert!(!r.near(&Rect::new(12.0, 20.0, 480.0, 600.0)));
        assert!(!r.near(&Rect::new(10.0, 20.0, 480.0, 650.0)));
    }

    #[test]
    fn the_window_config_agrees_with_the_constants() {
        let text = fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/tauri.conf.json")).unwrap();
        let v: Value = serde_json::from_str(&text).unwrap();
        let w = &v["app"]["windows"][0];
        assert_eq!(w["width"].as_f64(), Some(DEFAULT_WIDTH));
        assert_eq!(w["height"].as_f64(), Some(DEFAULT_HEIGHT));
        assert_eq!(w["minWidth"].as_f64(), Some(MIN_WIDTH));
        assert_eq!(w["minHeight"].as_f64(), Some(MIN_HEIGHT));
        assert_eq!(w["visible"], json!(false), "the window starts hidden until the interface restored it");
    }

    // The measured screen: 1920x1243 points, menu bar 43, Dock 100 at the bottom.
    fn measured(work_y: f64, work_h: f64) -> Screen {
        Screen { frame: Rect::new(0.0, 0.0, 1920.0, 1243.0), work: Rect::new(0.0, work_y, 1920.0, work_h) }
    }

    #[test]
    fn the_menu_bar_seen_once_holds_when_the_usable_area_lacks_it() {
        let mut bars = MenuBars::default();
        bars.observe(&measured(43.0, 1100.0));
        let lacking = [measured(0.0, 1143.0)];
        let placed = keep_reachable(Rect::new(800.0, 0.0, 480.0, 820.0), &lacking, &bars);
        assert_eq!(placed.y, 43.0, "the top strip must not lie under the menu bar");
    }

    #[test]
    fn a_later_lacking_report_does_not_lower_what_was_seen() {
        let mut bars = MenuBars::default();
        bars.observe(&measured(43.0, 1100.0));
        bars.observe(&measured(0.0, 1143.0));
        let placed = keep_reachable(Rect::new(800.0, 10.0, 480.0, 820.0), &[measured(0.0, 1143.0)], &bars);
        assert_eq!(placed.y, 43.0);
    }

    #[test]
    fn without_any_sighting_the_least_menu_bar_still_holds() {
        let placed = keep_reachable(Rect::new(800.0, 0.0, 480.0, 820.0), &[measured(0.0, 1143.0)], &MenuBars::default());
        assert_eq!(placed.y, MENU_BAR_MIN);
    }

    #[test]
    fn the_usable_area_wins_when_it_is_lower_than_the_menu_bar_seen() {
        let placed = keep_reachable(Rect::new(800.0, 0.0, 480.0, 600.0), &[measured(60.0, 1000.0)], &MenuBars::default());
        assert_eq!(placed.y, 60.0);
    }

    #[test]
    fn a_window_below_the_menu_bar_stays_where_it_is() {
        let r = Rect::new(800.0, 300.0, 480.0, 600.0);
        assert_eq!(keep_reachable(r, &[measured(43.0, 1100.0)], &MenuBars::default()), r);
    }

    #[test]
    fn the_menu_bar_of_one_screen_is_not_taken_for_another() {
        let mut bars = MenuBars::default();
        bars.observe(&measured(43.0, 1100.0));
        let other = Screen { frame: Rect::new(1920.0, 0.0, 1920.0, 1080.0), work: Rect::new(1920.0, 0.0, 1920.0, 1080.0) };
        let placed = keep_reachable(Rect::new(2500.0, 0.0, 480.0, 600.0), &[measured(43.0, 1100.0), other], &bars);
        assert_eq!(placed.y, MENU_BAR_MIN);
    }

    #[test]
    fn the_strip_stays_grabbable_sideways_and_at_the_bottom() {
        let screens = [measured(43.0, 1100.0)];
        let bars = MenuBars::default();
        let right = keep_reachable(Rect::new(1900.0, 300.0, 480.0, 600.0), &screens, &bars);
        assert_eq!(right.x, 1920.0 - GRAB_WIDTH);
        let left = keep_reachable(Rect::new(-700.0, 300.0, 480.0, 600.0), &screens, &bars);
        assert_eq!(left.x, GRAB_WIDTH - 480.0);
        let low = keep_reachable(Rect::new(800.0, 1240.0, 480.0, 600.0), &screens, &bars);
        assert_eq!(low.y, 1243.0 - GRAB_HEIGHT);
    }

    #[test]
    fn keeping_reachable_twice_changes_nothing() {
        let mut bars = MenuBars::default();
        bars.observe(&measured(43.0, 1100.0));
        let screens = [measured(0.0, 1143.0)];
        let once = keep_reachable(Rect::new(-900.0, -50.0, 480.0, 820.0), &screens, &bars);
        assert_eq!(keep_reachable(once, &screens, &bars), once);
    }

    #[test]
    fn no_screens_leave_the_rectangle_alone() {
        let r = Rect::new(1.0, 2.0, 3.0, 4.0);
        assert_eq!(keep_reachable(r, &[], &MenuBars::default()), r);
    }
}
