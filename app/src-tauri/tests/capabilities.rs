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
