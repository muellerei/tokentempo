#!/bin/bash
# Installs tokentempo for the current macOS user.
#   ./install.sh [--no-statusline] [--no-swiftbar] [--core-only]
#   --core-only only replaces the program files of an installed core (what the Mac app build runs).
set -euo pipefail

APP_NAME="tokentempo"
LABEL="io.github.muellerei.tokentempo.collector"
DATA_DIR="$HOME/Library/Application Support/$APP_NAME"
APP_DIR="$DATA_DIR/app"
BIN="$DATA_DIR/bin/$APP_NAME"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
CLAUDE_SETTINGS="$HOME/.claude/settings.json"
SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

WITH_STATUSLINE=1
WITH_SWIFTBAR=1
CORE_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --no-statusline) WITH_STATUSLINE=0 ;;
    --no-swiftbar) WITH_SWIFTBAR=0 ;;
    --core-only) CORE_ONLY=1 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

[[ "$(uname -s)" == "Darwin" ]] || { echo "This installer is for macOS." >&2; exit 1; }

find_python() {
  local candidate
  for candidate in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if [[ -x "$candidate" ]] && "$candidate" -c 'import sys, sqlite3; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

PYTHON="$(find_python)" || {
  echo "Python 3.9+ not found. Install the Xcode Command Line Tools (xcode-select --install) or Homebrew Python." >&2
  exit 1
}
echo "Using Python: $PYTHON"

# 1. Application files
mkdir -p "$APP_DIR" "$DATA_DIR/bin" "$DATA_DIR/logs"
rm -rf "$APP_DIR/tokentempo"
cp -R "$SOURCE_DIR/src/tokentempo" "$APP_DIR/"
cp "$SOURCE_DIR/src/cli.py" "$APP_DIR/cli.py"
cp "$SOURCE_DIR/scripts/settings_tool.py" "$APP_DIR/settings_tool.py"

cat > "$BIN" <<WRAPPER
#!/bin/bash
exec "$PYTHON" "$APP_DIR/cli.py" "\$@"
WRAPPER
chmod +x "$BIN"
echo "Installed to $APP_DIR"
[[ "$CORE_ONLY" == 1 ]] && exit 0
echo "Start history from Claude Code session logs: $("$BIN" bootstrap --force || echo skipped)"

# 2. Background collector (launchd, every 15 minutes; it backs off on its own)
# Run it through the wrapper: macOS lists the background item under the file name of the
# program, and with the interpreter there it showed up as "python3".
mkdir -p "$(dirname "$PLIST")"
cat > "$PLIST" <<PLISTXML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$BIN</string>
    <string>collect</string>
  </array>
  <key>StartInterval</key><integer>900</integer>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>LowPriorityIO</key><true/>
  <key>StandardOutPath</key><string>$DATA_DIR/logs/collector.log</string>
  <key>StandardErrorPath</key><string>$DATA_DIR/logs/collector.log</string>
</dict>
</plist>
PLISTXML
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if launchctl bootstrap "gui/$(id -u)" "$PLIST"; then
  echo "Collector scheduled (launchd: $LABEL)"
else
  echo "Warning: could not schedule the collector. Run ./install.sh once from Terminal." >&2
fi

# 3. Claude Code statusline (main data source)
if [[ "$WITH_STATUSLINE" == 1 ]]; then
  "$PYTHON" "$APP_DIR/settings_tool.py" install "$CLAUDE_SETTINGS" "'$BIN' statusline" "$DATA_DIR/config.json"
fi

# 4. SwiftBar plugin (menu bar)
if [[ "$WITH_SWIFTBAR" == 1 ]]; then
  PLUGIN_DIR="$(defaults read com.ameba.SwiftBar PluginDirectory 2>/dev/null || true)"
  if [[ -n "$PLUGIN_DIR" && -d "$PLUGIN_DIR" ]]; then
    PLUGIN="$PLUGIN_DIR/tokentempo.2m.sh"
    cat > "$PLUGIN" <<PLUGINSH
#!/bin/bash
# <xbar.title>tokentempo</xbar.title>
# <xbar.desc>Claude subscription usage vs. elapsed time, with forecast.</xbar.desc>
# <swiftbar.hideAbout>true</swiftbar.hideAbout>
# <swiftbar.hideRunInTerminal>true</swiftbar.hideRunInTerminal>
# <swiftbar.hideLastUpdated>true</swiftbar.hideLastUpdated>
exec "$PYTHON" "$APP_DIR/cli.py" menu
PLUGINSH
    chmod +x "$PLUGIN"
    open -g "swiftbar://refreshallplugins" 2>/dev/null || true
    echo "SwiftBar plugin installed: $PLUGIN"
  else
    echo "SwiftBar not found or not set up. Install it (brew install --cask swiftbar), choose a plugin folder, then run ./install.sh again."
  fi
fi

echo
echo "Done. Use Claude Code once; the menu bar shows your usage after the first answer."
echo "Optional fallback via the undocumented usage endpoint: \"$BIN\" config api_fallback on"
