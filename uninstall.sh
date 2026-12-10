#!/bin/bash
# Removes tokentempo: runs `tokentempo teardown`. Usage history is kept unless --purge is given.
#   ./uninstall.sh [--purge] [--dry-run]
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${TOKENTEMPO_HOME:-$HOME/Library/Application Support/tokentempo}"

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

# The installed wrapper first; without it (or its Python) the clone does the same work.
if [[ -x "$DATA_DIR/bin/tokentempo" ]]; then
  exec "$DATA_DIR/bin/tokentempo" teardown "$@"
fi

for candidate in "${CANDIDATES[@]}"; do
  if [[ -x "$candidate" ]] && trusted_python "$candidate"; then
    exec "$candidate" "$SOURCE_DIR/src/cli.py" teardown "$@"
  fi
done
echo "Python 3.9+ not found. Install the Xcode Command Line Tools (xcode-select --install) or Homebrew Python." >&2
exit 1
