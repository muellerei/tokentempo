//! `core` against a test program instead of the real core.

use std::fs;
use std::ops::Deref;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};
use tokentempo_app::core::run_at;

fn script(dir: &Path, name: &str, body: &str) -> PathBuf {
    let p = dir.join(name);
    fs::write(&p, format!("#!/bin/sh\n{body}\n")).unwrap();
    fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
    p
}

/// A test folder that removes itself when the test ends, also after a failed assertion.
struct TmpDir(PathBuf);

impl Deref for TmpDir {
    type Target = Path;
    fn deref(&self) -> &Path {
        &self.0
    }
}

impl Drop for TmpDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn tmp(tag: &str) -> TmpDir {
    let d = std::env::temp_dir().join(format!("tt-core-{tag}-{}", std::process::id()));
    // A killed run leaves its folder behind. When the system hands out the same process ID again, the
    // files of that run would still be there (a marker that already exists, arguments logged twice).
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(&d).unwrap();
    TmpDir(d)
}

fn v(a: &[&str]) -> Vec<String> {
    a.iter().map(|s| s.to_string()).collect()
}

fn alive(pid: i32) -> bool {
    std::process::Command::new("kill")
        .args(["-0", &pid.to_string()])
        .stderr(std::process::Stdio::null())
        .status()
        .unwrap()
        .success()
}

#[test]
fn allowed_call_returns_code_stdout_stderr() {
    let d = tmp("ok");
    let p = script(&d, "prog", "echo out; echo err >&2; exit 3");
    let r = run_at(&p, &v(&["json"]), Duration::from_secs(5)).unwrap();
    assert_eq!((r.code, r.stdout.as_str(), r.stderr.as_str()), (3, "out\n", "err\n"));
}

#[test]
fn rejected_calls_start_no_process() {
    let d = tmp("rej");
    let marker = d.join("started");
    let p = script(&d, "prog", &format!("touch '{}'", marker.display()));
    for a in [
        v(&["json", "extra"]),
        v(&["budget", "--json"]),
        v(&["jso"]),
        v(&["/bin/ls"]),
        v(&[]),
    ] {
        assert!(run_at(&p, &a, Duration::from_secs(5)).is_err(), "{a:?}");
    }
    assert!(!marker.exists());
    // The allowed form does start it.
    run_at(&p, &v(&["json"]), Duration::from_secs(5)).unwrap();
    assert!(marker.exists());
}

#[test]
fn only_the_three_language_values_start_the_core() {
    let d = tmp("lang");
    let out = d.join("args");
    let p = script(&d, "prog", &format!("echo \"$@\" >> '{}'", out.display()));
    for value in ["auto", "de", "en"] {
        run_at(&p, &v(&["config", "language", value]), Duration::from_secs(5)).unwrap();
    }
    for value in ["xx", "DE", "de en", ""] {
        assert!(run_at(&p, &v(&["config", "language", value]), Duration::from_secs(5)).is_err(), "{value:?}");
    }
    let seen = fs::read_to_string(&out).unwrap();
    assert_eq!(seen, "config language auto\nconfig language de\nconfig language en\n");
}

#[test]
fn environment_reaches_the_core() {
    let d = tmp("env");
    let p = script(&d, "prog", "printf %s \"$TOKENTEMPO_HOME\"");
    std::env::set_var("TOKENTEMPO_HOME", "/some/copy");
    let r = run_at(&p, &v(&["json"]), Duration::from_secs(5)).unwrap();
    assert_eq!(r.stdout, "/some/copy");
}

#[test]
fn timeout_ends_the_whole_process_group() {
    let d = tmp("kill");
    let pids = d.join("pids");
    // The program starts a child and sleeps 60 s itself; with `warm` it ends at once.
    let p = script(
        &d,
        "prog",
        &format!(
            "[ \"$1\" = warm ] && exit 0\nsleep 60 &\necho $! > '{0}'\necho $$ >> '{0}'\nsleep 60",
            pids.display()
        ),
    );
    // macOS checks a new executable at its first start (measured: 0.19 s median, up to 0.38 s while
    // the Python suite ran, 0.01 s for the second start). That check must not eat the 2 s limit: a
    // start slower than the limit got killed before it wrote its pids, and the test failed.
    let warm = std::process::Command::new(&p).arg("warm").status().unwrap();
    assert!(warm.success(), "{warm:?}");
    let t = Instant::now();
    let r = run_at(&p, &v(&["json"]), Duration::from_secs(2));
    assert!(r.is_err(), "{r:?}");
    assert!(t.elapsed() < Duration::from_secs(10));
    let list: Vec<i32> = fs::read_to_string(&pids)
        .expect("the program did not write its pids before the limit")
        .lines()
        .map(|l| l.trim().parse().unwrap())
        .collect();
    assert_eq!(list.len(), 2, "{list:?}");
    // The orphaned child is gone only once launchd has reaped it (measured: up to 0.06 s under full
    // CPU load), so wait with a bound instead of a fixed time.
    let deadline = Instant::now() + Duration::from_secs(5);
    for pid in list {
        while alive(pid) && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(20));
        }
        assert!(!alive(pid), "pid {pid} still alive");
    }
}
