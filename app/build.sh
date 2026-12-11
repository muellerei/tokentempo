#!/bin/bash
# Builds TokenTempo.app, stops a running instance and installs it to ~/Applications.
# A failed build stops before the installed app is touched. An installed core is refreshed too, so the
# app and the core it calls never differ (data, settings and the collector stay as they are).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
dest_dir="$HOME/Applications"
dest="$dest_dir/TokenTempo.app"
built="$here/src-tauri/target/release/bundle/macos/TokenTempo.app"

cd "$here/src-tauri"
cargo tauri build --bundles app

[ -d "$built" ] || { echo "build.sh: $built missing" >&2; exit 1; }

core="$HOME/Library/Application Support/tokentempo/bin/tokentempo"
if [ -x "$core" ]; then
    "$here/../install.sh" --core-only
fi

# Quit a running instance (Cmd+Q path first, then by process path).
if pgrep -f "$dest/Contents/MacOS/" >/dev/null 2>&1; then
    osascript -e 'tell application id "io.github.muellerei.tokentempo" to quit' >/dev/null 2>&1 || true
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        pgrep -f "$dest/Contents/MacOS/" >/dev/null 2>&1 || break
        sleep 0.5
    done
    pkill -f "$dest/Contents/MacOS/" >/dev/null 2>&1 || true
fi

mkdir -p "$dest_dir"
stage="$(mktemp -d "$dest.new-XXXXXX")"
previous="$dest.old-${stage##*.new-}"
ditto "$built" "$stage/TokenTempo.app"
if [ -e "$dest" ] || [ -L "$dest" ]; then
    if ! mv "$dest" "$previous"; then
        rm -rf "$stage"
        exit 1
    fi
fi
# Resolve the bundle name inside Applications even if another setup restored $dest.
if ! mv "$stage/TokenTempo.app" "$dest_dir/"; then
    if [ -e "$previous" ] || [ -L "$previous" ]; then
        if [ -e "$dest" ] || [ -L "$dest" ] || ! mv "$previous" "$dest"; then
            echo "build.sh: could not restore the previous app; it is saved at $previous" >&2
            exit 1
        fi
    fi
    rm -rf "$stage"
    exit 1
fi
rm -rf "$stage" "$previous"

echo "Installed: $dest"
