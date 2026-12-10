#!/bin/bash
# Installs tokentempo for the current macOS user: runs `tokentempo setup` from this clone.
#   ./install.sh [--no-statusline] [--guard] [--mcp] [--skill-link] [--replace-collector] [--core-only] [--dry-run]
#   --guard, --mcp and --skill-link add the guard hook, the MCP server and the skill link (see `tokentempo setup`).
#   --replace-collector takes over the collector another installation loaded (setup leaves it alone otherwise).
#   --core-only only replaces the program files of an installed core (what the Mac app build runs).
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

for arg in "$@"; do
  case "$arg" in
    --no-statusline|--guard|--mcp|--skill-link|--replace-collector|--core-only|--dry-run) ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

[[ "$(uname -s)" == "Darwin" ]] || { echo "This installer is for macOS." >&2; exit 1; }

# A program of another account must not run with our rights: only root and the current user count.
# `stat -L` follows links, so a link to a foreign file fails and a link to an own file passes.
owned_by_us() {
  local owner
  owner="$(stat -L -f %u "$1" 2>/dev/null)"
  [[ "$owner" =~ ^[0-9]+$ ]] || owner="$(stat -L -c %u "$1" 2>/dev/null)" || return 1
  [[ "$owner" == 0 || "$owner" == "$(id -u)" ]]
}

# The wrapper and the scripts keep a link as written, so the link and its folder must not be writable for others
# either: only the owner (us or root) may write, the group only if it is admin (Homebrew's folders), nobody else.
# No `stat -L` here: this looks at the link itself.
place_safe() {
  local owner mode group
  read -r owner mode group < <(stat -f '%u %Lp %g' "$1" 2>/dev/null) || return 1
  [[ "$owner" =~ ^[0-9]+$ && "$mode" =~ ^[0-7]+$ ]] || return 1
  [[ "$owner" == 0 || "$owner" == "$(id -u)" ]] || return 1
  (( (8#$mode & 8#002) == 0 )) || return 1
  (( (8#$mode & 8#020) == 0 )) || [[ "$group" == 80 ]]
}

trusted_python() {
  owned_by_us "$1" && place_safe "$1" && place_safe "$(dirname "$1")"
}

# TOKENTEMPO_PYTHON_CANDIDATES (space separated) replaces the list; the tests use it, nothing else sets it.
# shellcheck disable=SC2206
CANDIDATES=(${TOKENTEMPO_PYTHON_CANDIDATES:-/opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3})

find_python() {
  local candidate
  for candidate in "${CANDIDATES[@]}"; do
    if [[ -x "$candidate" ]] && trusted_python "$candidate" && "$candidate" -c 'import sys, sqlite3; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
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
