#!/bin/bash
# Installs tokentempo for the current macOS user: runs `tokentempo setup` from this clone.
#   ./install.sh [--no-statusline] [--core-only] [--dry-run]
#   --core-only only replaces the program files of an installed core (what the Mac app build runs).
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

for arg in "$@"; do
  case "$arg" in
    --no-statusline|--core-only|--dry-run) ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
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

exec "$PYTHON" "$SOURCE_DIR/src/cli.py" setup --origin "$SOURCE_DIR" "$@"
