#!/bin/bash
# Builds TokenTempo.app, stops a running instance and installs it to ~/Applications.
# A failed build stops before the installed app is touched.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
dest_dir="$HOME/Applications"
dest="$dest_dir/TokenTempo.app"
built="$here/src-tauri/target/release/bundle/macos/TokenTempo.app"

cd "$here/src-tauri"
cargo tauri build --bundles app

[ -d "$built" ] || { echo "build.sh: $built missing" >&2; exit 1; }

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
stage="$(mktemp -d "$dest_dir/.TokenTempo-XXXXXX")"
ditto "$built" "$stage/TokenTempo.app"
rm -rf "$dest"
mv "$stage/TokenTempo.app" "$dest"
rmdir "$stage"

echo "Installed: $dest"
