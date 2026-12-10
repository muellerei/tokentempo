#!/usr/bin/env bash
# Print the CHANGELOG section of one release: the text under "## [<version>] - <date>"
# up to the next "## [" heading, without the heading and without blank lines at either end.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: release-notes.sh <version> [<changelog>]" >&2
  exit 2
fi

version="$1"
changelog="${2:-CHANGELOG.md}"

if [ ! -f "$changelog" ]; then
  echo "release-notes.sh: no such file: $changelog" >&2
  exit 1
fi

# The version is compared as a plain string (index/substr), never as a pattern,
# so dots match only dots and "0.1.0" cannot match "0.1.0-beta.1".
notes="$(awk -v version="$version" '
  /^## \[/ {
    if (found) { exit }
    close_at = index($0, "]")
    if (close_at > 0 && substr($0, 5, close_at - 5) == version && version != "Unreleased") {
      found = 1
    }
    next
  }
  found { print }
' "$changelog")"

# Trim blank lines at both ends; the command substitution already dropped trailing newlines.
notes="$(printf '%s\n' "$notes" | sed -e '/./,$!d')"

if [ -z "$notes" ]; then
  echo "release-notes.sh: no notes for version $version in $changelog" >&2
  exit 1
fi

printf '%s\n' "$notes"
