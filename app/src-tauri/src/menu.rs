//! The tray menu as the UI sends it, and the small facts the shell answers without a window.
//! No Tauri types: `cargo test` checks it without an app.

use serde_json::Value;

const ID_PREFIX: &str = "tray-menu-";
const APP_ID_PREFIX: &str = "app-menu-";

/// Where macOS lets the user switch notifications and the Dock badge on. Opened with `open`.
pub const NOTIFICATION_SETTINGS_URL: &str =
    "x-apple.systempreferences:com.apple.Notifications-Settings.extension";

/// The global shortcuts the shell may register. Fixed list, like the core calls.
pub const SHORTCUTS: &[&str] = &["Alt+Shift+T"];

pub fn shortcut_allowed(accelerator: &str) -> bool {
    SHORTCUTS.contains(&accelerator)
}

/// The application menu as the UI sends it: one submenu (the app menu) and optionally the
/// standard Edit menu; the UI may name the Edit and Window menus and the close entry. Quit, Hide and
/// "close window" are added by the shell, not the UI.
#[derive(Debug, Clone, PartialEq)]
pub struct AppMenu {
    pub title: String,
    pub items: Vec<Entry>,
    pub edit: bool,
    pub edit_title: String,
    pub window_title: String,
    pub close_label: String,
    /// Names of the predefined entries the UI sent (`hide`, `quit`, `undo` ...); see `name`.
    names: std::collections::HashMap<&'static str, String>,
}

/// Predefined entries by the key the UI uses, with the English name they get without one.
/// `{}` stands for the title of the app menu. The first group belongs to the app menu, the second to Edit.
const APP_NAMES: &[(&str, &str)] = &[("hide", "Hide {}"), ("hideOthers", "Hide Others"), ("quit", "Quit {}")];
const EDIT_NAMES: &[(&str, &str)] = &[
    ("undo", "Undo"),
    ("redo", "Redo"),
    ("cut", "Cut"),
    ("copy", "Copy"),
    ("paste", "Paste"),
    ("selectAll", "Select All"),
];

impl AppMenu {
    /// Name of a predefined entry: what the UI sent, else the English default. The system would name
    /// these by the language of the system, not by the language of the app.
    pub fn name(&self, key: &str) -> String {
        if let Some(n) = self.names.get(key) {
            return n.clone();
        }
        let default = APP_NAMES.iter().chain(EDIT_NAMES).find(|(k, _)| *k == key).map(|(_, d)| *d).unwrap_or("");
        default.replace("{}", &self.title)
    }

    /// English until the UI sends its own titles.
    pub fn new(title: &str) -> Self {
        AppMenu {
            title: title.into(),
            items: Vec::new(),
            edit: false,
            edit_title: "Edit".into(),
            window_title: "Window".into(),
            close_label: "Close Window".into(),
            names: Default::default(),
        }
    }
}

/// Reads the `items` of `Menu.setApplicationMenu`. A click comes back as the position in the
/// submenu array.
pub fn parse_app_menu(value: &Value) -> Result<AppMenu, String> {
    let list = value.as_array().ok_or("menu must be a list")?;
    let mut menu = AppMenu::new("");
    let mut have_sub = false;
    for top in list {
        if let Some(sub) = top.get("submenu") {
            if have_sub {
                return Err("only one submenu is supported".into());
            }
            have_sub = true;
            menu.title = top
                .get("label")
                .and_then(Value::as_str)
                .ok_or("submenu needs a label")?
                .to_string();
            menu.items = parse_menu(sub)?;
            read_names(top, APP_NAMES, &mut menu.names)?;
        } else {
            let text = |key: &str, into: &mut String| -> Result<(), String> {
                match top.get(key) {
                    None => Ok(()),
                    Some(v) => {
                        *into = v.as_str().ok_or(format!("{key} must be text"))?.to_string();
                        Ok(())
                    }
                }
            };
            match top.get("role").and_then(Value::as_str) {
                Some("editMenu") => {
                    menu.edit = true;
                    text("label", &mut menu.edit_title)?;
                    read_names(top, EDIT_NAMES, &mut menu.names)?;
                }
                Some("windowMenu") => {
                    text("label", &mut menu.window_title)?;
                    text("closeLabel", &mut menu.close_label)?;
                }
                other => return Err(format!("unknown menu role: {other:?}")),
            }
        }
    }
    if !have_sub {
        return Err("menu needs a submenu".into());
    }
    Ok(menu)
}

/// Reads the optional `labels` object of a menu entry: only the keys of `allowed`, only text.
fn read_names(
    top: &Value,
    allowed: &[(&'static str, &str)],
    into: &mut std::collections::HashMap<&'static str, String>,
) -> Result<(), String> {
    let Some(labels) = top.get("labels") else { return Ok(()) };
    let labels = labels.as_object().ok_or("labels must be an object")?;
    for (key, value) in labels {
        let (known, _) = allowed.iter().find(|(k, _)| k == key).ok_or(format!("unknown label: {key}"))?;
        into.insert(known, value.as_str().ok_or(format!("label {key} must be text"))?.to_string());
    }
    Ok(())
}

pub fn app_entry_id(index: usize) -> String {
    format!("{APP_ID_PREFIX}{index}")
}

/// The submenu position behind an application menu event id, `None` for other ids.
pub fn app_index_of_id(id: &str) -> Option<usize> {
    id.strip_prefix(APP_ID_PREFIX)?.parse().ok()
}

#[derive(Debug, Clone, PartialEq)]
pub enum Entry {
    Item { label: String, enabled: bool },
    Separator,
}

/// Reads the `menu` array of `tray.set`. A click comes back as the position in this array,
/// separators and disabled entries included.
pub fn parse_menu(value: &Value) -> Result<Vec<Entry>, String> {
    let items = value.as_array().ok_or("menu must be a list")?;
    items
        .iter()
        .map(|item| {
            if item.get("type").and_then(Value::as_str) == Some("separator") {
                return Ok(Entry::Separator);
            }
            if let Some(t) = item.get("type") {
                return Err(format!("unknown menu entry type: {t}"));
            }
            let label = item
                .get("label")
                .and_then(Value::as_str)
                .ok_or("menu entry needs a label")?
                .to_string();
            let enabled = item.get("enabled").and_then(Value::as_bool).unwrap_or(true);
            Ok(Entry::Item { label, enabled })
        })
        .collect()
}

pub fn entry_id(index: usize) -> String {
    format!("{ID_PREFIX}{index}")
}

/// The array position behind a menu event id, `None` for ids of other menus.
pub fn index_of_id(id: &str) -> Option<usize> {
    id.strip_prefix(ID_PREFIX)?.parse().ok()
}

/// State of a permission the shell owns. The menu bar item needs no consent.
pub fn permission_state(name: &str) -> &'static str {
    match name {
        "menu-bar" => "granted",
        _ => "unavailable",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_items_separators_and_disabled_entries() {
        let m = parse_menu(&json!([
            { "label": "Status", "enabled": false },
            { "type": "separator" },
            { "label": "Details öffnen" },
        ]))
        .unwrap();
        assert_eq!(
            m,
            vec![
                Entry::Item { label: "Status".into(), enabled: false },
                Entry::Separator,
                Entry::Item { label: "Details öffnen".into(), enabled: true },
            ]
        );
    }

    #[test]
    fn rejects_bad_menus() {
        assert!(parse_menu(&json!("x")).is_err());
        assert!(parse_menu(&json!([{ "enabled": true }])).is_err());
        assert!(parse_menu(&json!([{ "type": "submenu", "label": "x" }])).is_err());
    }

    #[test]
    fn ids_round_trip_the_array_position() {
        for i in [0, 3, 12] {
            assert_eq!(index_of_id(&entry_id(i)), Some(i));
        }
        assert_eq!(index_of_id("close-window"), None);
        assert_eq!(index_of_id("tray-menu-x"), None);
    }

    #[test]
    fn parses_the_application_menu() {
        let m = parse_app_menu(&json!([
            { "label": "TokenTempo", "submenu": [
                { "label": "Einstellungen …" },
                { "type": "separator" },
                { "label": "Jetzt aktualisieren" },
            ] },
            { "role": "editMenu" },
        ]))
        .unwrap();
        assert_eq!(m.title, "TokenTempo");
        assert!(m.edit);
        assert_eq!(m.items.len(), 3);
        assert_eq!(m.items[2], Entry::Item { label: "Jetzt aktualisieren".into(), enabled: true });
    }

    #[test]
    fn titles_of_the_edit_and_window_menu_come_from_the_ui() {
        let m = parse_app_menu(&json!([
            { "label": "A", "submenu": [] },
            { "role": "editMenu", "label": "Bearbeiten" },
            { "role": "windowMenu", "label": "Fenster", "closeLabel": "Fenster schließen" },
        ]))
        .unwrap();
        assert_eq!((m.edit_title.as_str(), m.window_title.as_str(), m.close_label.as_str()),
                   ("Bearbeiten", "Fenster", "Fenster schließen"));
        // Without them the English defaults stand, never a German word.
        let d = parse_app_menu(&json!([{ "label": "A", "submenu": [] }, { "role": "editMenu" }])).unwrap();
        assert_eq!((d.edit_title.as_str(), d.window_title.as_str(), d.close_label.as_str()),
                   ("Edit", "Window", "Close Window"));
        assert!(parse_app_menu(&json!([{ "label": "A", "submenu": [] }, { "role": "windowMenu", "label": 3 }])).is_err());
    }

    #[test]
    fn predefined_entries_take_their_names_from_the_ui() {
        let m = parse_app_menu(&json!([
            { "label": "TokenTempo", "submenu": [],
              "labels": { "hide": "H", "hideOthers": "HO", "quit": "Q" } },
            { "role": "editMenu", "label": "E",
              "labels": { "undo": "u", "redo": "r", "cut": "x", "copy": "c", "paste": "p", "selectAll": "a" } },
        ]))
        .unwrap();
        let got: Vec<String> = ["hide", "hideOthers", "quit", "undo", "redo", "cut", "copy", "paste", "selectAll"]
            .iter()
            .map(|k| m.name(k))
            .collect();
        assert_eq!(got, ["H", "HO", "Q", "u", "r", "x", "c", "p", "a"]);
    }

    #[test]
    fn predefined_entries_default_to_english_with_the_app_title() {
        let m = parse_app_menu(&json!([{ "label": "TokenTempo", "submenu": [] }])).unwrap();
        assert_eq!(m.name("hide"), "Hide TokenTempo");
        assert_eq!(m.name("hideOthers"), "Hide Others");
        assert_eq!(m.name("quit"), "Quit TokenTempo");
        assert_eq!(m.name("selectAll"), "Select All");
    }

    #[test]
    fn unknown_or_non_text_labels_fail() {
        assert!(parse_app_menu(&json!([{ "label": "A", "submenu": [], "labels": { "format": "x" } }])).is_err());
        assert!(parse_app_menu(&json!([{ "label": "A", "submenu": [], "labels": { "hide": 3 } }])).is_err());
        assert!(parse_app_menu(&json!([{ "label": "A", "submenu": [], "labels": "x" }])).is_err());
        assert!(parse_app_menu(&json!([{ "label": "A", "submenu": [] }, { "role": "editMenu", "labels": { "hide": "x" } }])).is_err());
    }

    #[test]
    fn edit_menu_is_optional_and_bad_menus_fail() {
        let only = parse_app_menu(&json!([{ "label": "A", "submenu": [] }])).unwrap();
        assert!(!only.edit);
        assert!(parse_app_menu(&json!([{ "role": "editMenu" }])).is_err());
        assert!(parse_app_menu(&json!([{ "label": "A", "submenu": [] }, { "role": "quit" }])).is_err());
        assert!(parse_app_menu(&json!([{ "label": "A", "submenu": [] }, { "label": "B", "submenu": [] }])).is_err());
        assert!(parse_app_menu(&json!([{ "submenu": [] }])).is_err());
        assert!(parse_app_menu(&json!("x")).is_err());
    }

    #[test]
    fn app_menu_ids_do_not_mix_with_tray_ids() {
        assert_eq!(app_index_of_id(&app_entry_id(2)), Some(2));
        assert_eq!(app_index_of_id(&entry_id(2)), None);
        assert_eq!(index_of_id(&app_entry_id(2)), None);
        assert_eq!(app_index_of_id("close-window"), None);
    }

    #[test]
    fn only_the_listed_shortcut_is_allowed() {
        assert!(shortcut_allowed("Alt+Shift+T"));
        assert!(!shortcut_allowed("Alt+Shift+Y"));
        assert!(!shortcut_allowed(""));
    }

    #[test]
    fn settings_url_is_the_notification_pane() {
        assert!(NOTIFICATION_SETTINGS_URL.starts_with("x-apple.systempreferences:"));
        assert!(NOTIFICATION_SETTINGS_URL.contains("Notifications"));
    }

    #[test]
    fn menu_bar_is_granted_everything_else_unavailable() {
        assert_eq!(permission_state("menu-bar"), "granted");
        assert_eq!(permission_state("notifications"), "unavailable");
    }
}
