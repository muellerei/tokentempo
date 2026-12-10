#!/bin/bash
# Removes tokentempo: runs `tokentempo teardown`. Usage history is kept unless --purge is given.
#   ./uninstall.sh [--purge] [--dry-run]
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${TOKENTEMPO_HOME:-$HOME/Library/Application Support/tokentempo}"

# The installed wrapper first; without it (or its Python) the clone does the same work.
if [[ -x "$DATA_DIR/bin/tokentempo" ]]; then
  exec "$DATA_DIR/bin/tokentempo" teardown "$@"
fi

for candidate in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if [[ -x "$candidate" ]]; then
    exec "$candidate" "$SOURCE_DIR/src/cli.py" teardown "$@"
  fi
done
echo "Python 3.9+ not found. Install the Xcode Command Line Tools (xcode-select --install) or Homebrew Python." >&2
exit 1
