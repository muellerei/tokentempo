//! The capability file lists only what the app uses; dragging the window needs its own right.

use serde_json::Value;

fn permissions() -> Vec<String> {
    let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/capabilities/default.json")).unwrap();
    let json: Value = serde_json::from_str(&text).unwrap();
    json["permissions"].as_array().unwrap().iter().map(|p| p.as_str().unwrap().to_string()).collect()
}

#[test]
fn window_dragging_is_allowed() {
    assert!(permissions().contains(&"core:window:allow-start-dragging".to_string()));
}

#[test]
fn no_plugin_rights_slipped_in() {
    assert!(permissions().iter().all(|p| p.starts_with("core:")));
}

#[test]
fn notification_and_shortcut_are_used_from_the_shell_only() {
    // The UI reaches both through the app's own commands; it holds no plugin right.
    let p = permissions();
    assert!(!p.iter().any(|r| r.starts_with("notification:") || r.starts_with("global-shortcut:")));
    assert_eq!(p.len(), 2, "only core:default and dragging: {p:?}");
}

#[test]
fn dependencies_are_tauri_serde_official_plugins_and_objc2_bindings() {
    let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/Cargo.toml")).unwrap();
    let section = text.split("[dependencies]").nth(1).unwrap();
    let section = section.split("\n[").next().unwrap();
    let names: Vec<&str> = section
        .lines()
        .filter_map(|l| l.split('=').next())
        .map(str::trim)
        .filter(|n| !n.is_empty())
        .collect();
    let allowed = [
        "tauri",
        "serde",
        "serde_json",
        "tauri-plugin-global-shortcut",
        "objc2-service-management",
        "tauri-plugin-single-instance",
        "objc2-user-notifications",
        "objc2-foundation",
        "objc2",
        "block2",
    ];
    for n in &names {
        assert!(allowed.contains(n), "dependency not allowed: {n}");
    }
    assert!(names.contains(&"objc2-user-notifications") && names.contains(&"tauri-plugin-global-shortcut"));
}

#[test]
fn the_lock_file_holds_no_notification_wrapper() {
    let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/Cargo.lock")).unwrap();
    for name in ["tauri-plugin-notification", "notify-rust", "mac-notification-sys"] {
        assert!(!text.contains(&format!("name = \"{name}\"")), "{name} is back in Cargo.lock");
    }
}

#[test]
fn the_cli_reference_lists_the_language_calls_of_the_shell() {
    let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../docs/cli.md")).unwrap();
    for value in ["auto", "de", "en"] {
        let call = format!("config language {value}");
        assert!(text.contains(&call), "docs/cli.md does not list `{call}`");
    }
}
