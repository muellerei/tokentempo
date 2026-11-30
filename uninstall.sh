#!/bin/bash
# Removes tokentempo. Usage history is kept unless --purge is given.
set -euo pipefail

APP_NAME="tokentempo"
LABEL="io.github.tokentempo.collector"
DATA_DIR="$HOME/Library/Application Support/$APP_NAME"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$PLIST"

if [[ -f "$DATA_DIR/app/settings_tool.py" ]]; then
  /usr/bin/env python3 "$DATA_DIR/app/settings_tool.py" uninstall "$HOME/.claude/settings.json" "" "$DATA_DIR/config.json" || true
fi

PLUGIN_DIR="$(defaults read com.ameba.SwiftBar PluginDirectory 2>/dev/null || true)"
[[ -n "$PLUGIN_DIR" ]] && rm -f "$PLUGIN_DIR/tokentempo.2m.sh"

rm -rf "$DATA_DIR/app" "$DATA_DIR/bin"
if [[ "${1:-}" == "--purge" ]]; then
  rm -rf "$DATA_DIR"
  echo "Removed including usage history."
else
  echo "Removed. Usage history kept in $DATA_DIR (use --purge to delete it)."
fi
