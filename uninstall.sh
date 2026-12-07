#!/bin/bash
# Removes tokentempo. Usage history is kept unless --purge is given.
set -euo pipefail

APP_NAME="tokentempo"
LABEL="io.github.muellerei.tokentempo.collector"
DATA_DIR="$HOME/Library/Application Support/$APP_NAME"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
# The Mac app's login item is registered with the system (SMAppService), which only the app itself can
# undo. Installations from before that wrote <product name>.plist, label = product name.
APP_LABEL="TokenTempo"
APP_PLIST="$HOME/Library/LaunchAgents/$APP_LABEL.plist"
APP_BUNDLE="$HOME/Applications/$APP_LABEL.app"
# What the app keeps itself, by bundle identifier: the first-run marker, WebKit storage, caches and
# the macOS preferences file. The marker must go with --purge, or a fresh install would not switch the
# login item on again.
APP_ID="io.github.muellerei.tokentempo"
APP_DIRS=("$HOME/Library/Application Support/$APP_ID" "$HOME/Library/WebKit/$APP_ID" "$HOME/Library/Caches/$APP_ID"
  "$HOME/Library/Preferences/$APP_ID.plist")

# Quit a running app first (same way as app/build.sh): launchd only knows it when started at login,
# and a running app would keep showing stale values and write its data and login item back.
if pgrep -f "$APP_BUNDLE/Contents/MacOS/" >/dev/null 2>&1; then
  osascript -e "tell application id \"$APP_ID\" to quit" >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    pgrep -f "$APP_BUNDLE/Contents/MacOS/" >/dev/null 2>&1 || break
    sleep 0.5
  done
  pkill -f "$APP_BUNDLE/Contents/MacOS/" >/dev/null 2>&1 || true
fi

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$PLIST"

# Old installations: unload the login item only when launchd has it loaded from this very file.
if launchctl print "gui/$(id -u)/$APP_LABEL" 2>/dev/null | grep -qF "path = $APP_PLIST"; then
  launchctl bootout "gui/$(id -u)/$APP_LABEL" 2>/dev/null || true
fi
rm -f "$APP_PLIST"

# Unregister the system login item through the app (it is not running any more, and the switch acts
# before the single-instance check). A build from before the switch existed ignores it and opens the
# app normally, so the call gets a time limit. A failure is reported, not fatal.
UNREGISTER_HINT="Could not unregister the login item; remove TokenTempo under System Settings > General > Login Items."
if [[ -x "$APP_BUNDLE/Contents/MacOS/tokentempo-app" ]]; then
  "$APP_BUNDLE/Contents/MacOS/tokentempo-app" --unregister-login-item &
  app_pid=$!
  for _ in $(seq 50); do
    kill -0 "$app_pid" 2>/dev/null || break
    sleep 0.1
  done
  if kill -0 "$app_pid" 2>/dev/null; then
    kill "$app_pid" 2>/dev/null || true
    wait "$app_pid" 2>/dev/null || true
    echo "$UNREGISTER_HINT" >&2
  elif ! wait "$app_pid"; then
    echo "$UNREGISTER_HINT" >&2
  fi
elif [[ -e "$HOME/Library/Application Support/$APP_ID/first-run-done" ]]; then
  # The app is gone but ran once, so it probably registered its login item, which then stays in the
  # system settings with nobody left to remove it. Must run before --purge deletes the marker.
  echo "$UNREGISTER_HINT" >&2
fi

if [[ -f "$DATA_DIR/app/settings_tool.py" ]]; then
  /usr/bin/env python3 "$DATA_DIR/app/settings_tool.py" uninstall "$HOME/.claude/settings.json" "" "$DATA_DIR/config.json" || true
fi

PLUGIN_DIR="$(defaults read com.ameba.SwiftBar PluginDirectory 2>/dev/null || true)"
[[ -n "$PLUGIN_DIR" ]] && rm -f "$PLUGIN_DIR/tokentempo.2m.sh"

rm -rf "$DATA_DIR/app" "$DATA_DIR/bin"
if [[ "${1:-}" == "--purge" ]]; then
  rm -rf "$DATA_DIR" "$APP_BUNDLE" "${APP_DIRS[@]}"
  echo "Removed the login item, the app $APP_BUNDLE, the usage history and the app's own data:"
  printf '  %s\n' "${APP_DIRS[@]}"
else
  echo "Removed the login item. The app $APP_BUNDLE and the usage history in $DATA_DIR are kept (use --purge to delete both)."
fi
