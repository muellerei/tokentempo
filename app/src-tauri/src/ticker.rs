//! The refresh clock. The UI timer is throttled while the window is hidden, so the shell
//! keeps the beat and sends an event. No Tauri types: `cargo test` checks it without an app.

use std::time::Duration;

/// Refresh interval (3 min).
pub const INTERVAL: Duration = Duration::from_secs(3 * 60);

/// Sleeps `interval`, then calls `emit`; repeats until `emit` returns false.
pub fn run(interval: Duration, mut emit: impl FnMut() -> bool) {
    loop {
        std::thread::sleep(interval);
        if !emit() {
            break;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    #[test]
    fn interval_is_three_minutes() {
        assert_eq!(INTERVAL.as_secs(), 180);
    }

    #[test]
    fn emits_once_per_interval_until_told_to_stop() {
        let start = Instant::now();
        let mut n = 0;
        run(Duration::from_millis(20), || {
            n += 1;
            n < 3
        });
        assert_eq!(n, 3);
        assert!(start.elapsed() >= Duration::from_millis(60));
    }
}
