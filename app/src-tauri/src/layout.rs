//! Where the window goes under the tray item. Pure geometry in one unit for all arguments (the shell passes
//! points), no Tauri types.

use crate::windowstate::Rect;

/// Top-left corner of a window of width `win_w`.
/// With the tray item known: centred under it, kept `margin` away from the screen edges.
/// Without: top right of the screen, `margin` away from both edges.
/// `screen` is the usable area (below the menu bar).
pub fn place(win_w: f64, tray: Option<Rect>, screen: Rect, margin: f64) -> (i32, i32) {
    let min_x = screen.x + margin;
    let max_x = ((screen.x + screen.width) - win_w - margin).max(min_x);
    match tray {
        Some(t) => {
            let x = (t.x + t.width / 2.0 - win_w / 2.0).clamp(min_x, max_x);
            let y = (t.y + t.height).max(screen.y);
            (x.round() as i32, y.round() as i32)
        }
        None => (max_x.round() as i32, (screen.y + margin).round() as i32),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SCREEN: Rect = Rect { x: 0.0, y: 50.0, width: 2000.0, height: 1200.0 };

    #[test]
    fn centred_under_the_tray_item() {
        let tray = Rect::new(1000.0, 0.0, 60.0, 50.0);
        assert_eq!(place(400.0, Some(tray), SCREEN, 16.0), (830, 50));
    }

    #[test]
    fn kept_inside_the_right_edge() {
        let tray = Rect::new(1950.0, 0.0, 40.0, 50.0);
        assert_eq!(place(400.0, Some(tray), SCREEN, 16.0), (1584, 50));
    }

    #[test]
    fn kept_inside_the_left_edge_of_a_second_screen() {
        let screen = Rect::new(-1000.0, 50.0, 1000.0, 800.0);
        let tray = Rect::new(-990.0, 0.0, 30.0, 50.0);
        assert_eq!(place(400.0, Some(tray), screen, 16.0), (-984, 50));
    }

    #[test]
    fn without_a_tray_item_top_right_with_margin() {
        assert_eq!(place(400.0, None, SCREEN, 16.0), (1584, 66));
    }

    #[test]
    fn window_wider_than_the_screen_sticks_to_the_left() {
        let screen = Rect::new(0.0, 50.0, 300.0, 500.0);
        assert_eq!(place(400.0, None, screen, 10.0), (10, 60));
    }

    #[test]
    fn never_above_the_usable_area() {
        let tray = Rect::new(1000.0, 0.0, 60.0, 20.0);
        assert_eq!(place(400.0, Some(tray), SCREEN, 16.0).1, 50);
    }
}
