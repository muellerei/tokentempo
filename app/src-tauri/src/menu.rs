//! The tray menu as the UI sends it, and the small facts the shell answers without a window.
//! No Tauri types: `cargo test` checks it without an app.

use serde_json::Value;

const ID_PREFIX: &str = "tray-menu-";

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
    fn menu_bar_is_granted_everything_else_unavailable() {
        assert_eq!(permission_state("menu-bar"), "granted");
        assert_eq!(permission_state("notifications"), "unavailable");
    }
}
