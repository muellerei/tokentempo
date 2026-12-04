#!/bin/bash
# Removes tokentempo. Usage history is kept unless --purge is given.
set -euo pipefail

APP_NAME="tokentempo"
LABEL="io.github.tokentempo.collector"
DATA_DIR="$HOME/Library/Application Support/$APP_NAME"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
# The Mac app's login item: the autostart plugin writes <product name>.plist, label = product name.
APP_LABEL="TokenTempo"
APP_PLIST="$HOME/Library/LaunchAgents/$APP_LABEL.plist"
APP_BUNDLE="$HOME/Applications/$APP_LABEL.app"
# What the app keeps itself, by bundle identifier: the first-run marker, WebKit storage and caches.
# The marker must go with --purge, or a fresh install would not switch the login item on again.
APP_ID="io.github.tokentempo.app"
APP_DIRS=("$HOME/Library/Application Support/$APP_ID" "$HOME/Library/WebKit/$APP_ID" "$HOME/Library/Caches/$APP_ID")

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$PLIST"

# Unload the login item only when launchd has it loaded from this very file.
if launchctl print "gui/$(id -u)/$APP_LABEL" 2>/dev/null | grep -qF "path = $APP_PLIST"; then
  launchctl bootout "gui/$(id -u)/$APP_LABEL" 2>/dev/null || true
fi
rm -f "$APP_PLIST"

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
