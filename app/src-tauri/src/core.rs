//! Fixed list of core calls: no shell, time limit, whole process group ends on timeout.
//! No Tauri dependency, so `cargo test` runs it without a window.

use std::io::Read;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

const ALLOWED: &[&[&str]] = &[
    &["json"],
    &["json", "--no-costs"],
    &["collect", "--force"],
    &["collect", "--forget-names"],
    &["config", "api_fallback", "on"],
    &["config", "api_fallback", "off"],
    &["config", "language", "auto"],
    &["config", "language", "de"],
    &["config", "language", "en"],
    &["config", "detected_periods", "on"],
    &["config", "detected_periods", "off"],
    &["config", "collect_names", "on"],
    &["config", "collect_names", "off"],
];

pub const LIMIT_DEFAULT: Duration = Duration::from_secs(30);
pub const LIMIT_LONG: Duration = Duration::from_secs(100);

#[derive(Debug, PartialEq)]
pub struct Output {
    pub code: i32,
    pub stdout: String,
    pub stderr: String,
}

extern "C" {
    fn killpg(pgrp: i32, sig: i32) -> i32;
}
const SIGKILL: i32 = 9;

/// Exact match against the fixed list.
pub fn allowed(args: &[String]) -> bool {
    ALLOWED
        .iter()
        .any(|a| a.len() == args.len() && a.iter().zip(args).all(|(x, y)| x == y))
}

/// `collect --force` may fetch the usage endpoint over the network and needs longer. So does `json`
/// with the costs: without a valid cache it took up to 62.7 s on a loaded machine, and ending it
/// earlier also loses the cache it was about to write.
pub fn limit_for(args: &[String]) -> Duration {
    match args.iter().map(String::as_str).collect::<Vec<_>>().as_slice() {
        ["collect", ..] | ["json"] => LIMIT_LONG,
        _ => LIMIT_DEFAULT,
    }
}

pub fn bin_path() -> PathBuf {
    let home = std::env::var_os("HOME").unwrap_or_default();
    PathBuf::from(home).join("Library/Application Support/tokentempo/bin/tokentempo")
}

pub fn installed() -> bool {
    bin_path().exists()
}

pub fn run(args: &[String]) -> Result<Output, String> {
    run_at(&bin_path(), args, limit_for(args))
}

/// Same as `run` with another program and limit (tests).
pub fn run_at(program: &Path, args: &[String], limit: Duration) -> Result<Output, String> {
    if !allowed(args) {
        return Err("call not allowed".into());
    }
    let mut child = Command::new(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0)
        .spawn()
        .map_err(|e| format!("cannot start core: {e}"))?;
    let pgid = child.id() as i32;
    let mut out = child.stdout.take().unwrap();
    let mut err = child.stderr.take().unwrap();
    let t_out = std::thread::spawn(move || {
        let mut b = Vec::new();
        let _ = out.read_to_end(&mut b);
        b
    });
    let t_err = std::thread::spawn(move || {
        let mut b = Vec::new();
        let _ = err.read_to_end(&mut b);
        b
    });
    let start = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(s)) => break Some(s),
            Ok(None) if start.elapsed() >= limit => break None,
            Ok(None) => std::thread::sleep(Duration::from_millis(20)),
            Err(e) => return Err(e.to_string()),
        }
    };
    if status.is_none() {
        // Kill the whole group, also children that outlive the core.
        unsafe { killpg(pgid, SIGKILL) };
        let _ = child.wait();
    }
    let stdout = t_out.join().unwrap_or_default();
    let stderr = t_err.join().unwrap_or_default();
    match status {
        Some(s) => Ok(Output {
            code: s.code().unwrap_or(-1),
            stdout: String::from_utf8_lossy(&stdout).into_owned(),
            stderr: String::from_utf8_lossy(&stderr).into_owned(),
        }),
        None => Err(format!("core timed out after {} s", limit.as_secs())),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v(a: &[&str]) -> Vec<String> {
        a.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn accepts_exactly_the_list() {
        for a in ALLOWED {
            assert!(allowed(&v(a)), "{a:?}");
        }
    }

    #[test]
    fn rejects_everything_else() {
        for a in [
            v(&[]),
            v(&["json", "--x"]),
            v(&["json", "--no-cost"]),
            v(&["json", "--no-costs", "--x"]),
            v(&["--no-costs"]),
            v(&["jso"]),
            v(&["jsonx"]),
            v(&["budget", "--json"]),
            v(&["collect"]),
            v(&["collect", "--forc"]),
            v(&["config", "usage_probe", "on"]),
            v(&["config", "usage_probe", "off"]),
            v(&["config", "api_fallback", "maybe"]),
            v(&["config", "api_fallback"]),
            v(&["config", "other", "on"]),
            v(&["config", "language"]),
            v(&["config", "language", "fr"]),
            v(&["config", "language", "DE"]),
            v(&["config", "language", ""]),
            v(&["config", "language", "de", "en"]),
            v(&["config", "language", "de;en"]),
            v(&["/bin/ls"]),
            v(&["../json"]),
        ] {
            assert!(!allowed(&a), "{a:?}");
        }
    }

    #[test]
    fn json_without_costs_is_allowed() {
        assert!(allowed(&v(&["json", "--no-costs"])));
    }

    #[test]
    fn language_is_one_entry_per_value() {
        for value in ["auto", "de", "en"] {
            assert!(allowed(&v(&["config", "language", value])), "{value}");
        }
        let entries = ALLOWED.iter().filter(|a| a.len() == 3 && a[1] == "language").count();
        assert_eq!(entries, 3);
    }

    #[test]
    fn switches_of_the_analysis_are_allowed_with_on_and_off_only() {
        for key in ["detected_periods", "collect_names"] {
            for value in ["on", "off"] {
                assert!(allowed(&v(&["config", key, value])), "{key} {value}");
            }
            assert!(!allowed(&v(&["config", key])), "{key}");
            assert!(!allowed(&v(&["config", key, "maybe"])), "{key}");
            assert!(!allowed(&v(&["config", key, "on", "x"])), "{key}");
        }
    }

    #[test]
    fn forgetting_the_stored_names_is_allowed_exactly_so() {
        assert!(allowed(&v(&["collect", "--forget-names"])));
        assert!(!allowed(&v(&["collect"])));
        assert!(!allowed(&v(&["collect", "--forget-names", "--force"])));
        assert!(!allowed(&v(&["collect", "--forget-names", "x"])));
    }

    #[test]
    fn limits_are_30_and_100_seconds() {
        assert_eq!(limit_for(&v(&["json"])), Duration::from_secs(100));
        assert_eq!(limit_for(&v(&["json", "--no-costs"])), Duration::from_secs(30));
        assert_eq!(limit_for(&v(&["config", "api_fallback", "on"])), Duration::from_secs(30));
        assert_eq!(limit_for(&v(&["config", "language", "de"])), Duration::from_secs(30));
        assert_eq!(limit_for(&v(&["collect", "--force"])), Duration::from_secs(100));
        assert_eq!(limit_for(&v(&["collect", "--forget-names"])), Duration::from_secs(100));
    }

    #[test]
    fn path_is_under_home_application_support() {
        let p = bin_path();
        assert!(p.ends_with("Library/Application Support/tokentempo/bin/tokentempo"));
    }
}
