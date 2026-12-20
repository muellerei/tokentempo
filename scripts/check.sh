#!/bin/sh
# Full baseline of the repo: scripts/check.sh [python] [ui] [rust], all parts without arguments.
# The core runs twice because /usr/bin/python3 (3.9) is the oldest interpreter it must support.
# Prints one summary line per part, the full output of a failing part, and exits non-zero if any part fails.
set -u
root=$(cd "$(dirname "$0")/.." && pwd)
parts=${*:-python ui rust}
status=0

run() {
    label=$1
    dir=$2
    shift 2
    out=$(cd "$root/$dir" && "$@" 2>&1)
    if [ $? -eq 0 ]; then
        printf '%-22s ok   %s\n' "$label" "$(printf '%s\n' "$out" | grep -E '^(Ran |ℹ tests |test result)' | head -n 1)"
    else
        printf '%-22s FAIL\n%s\n' "$label" "$out"
        status=1
    fi
}

for part in $parts; do
    case $part in
        python)
            run "python3 ($(python3 --version 2>&1 | cut -d' ' -f2))" tests python3 -m unittest discover -s .
            run "/usr/bin/python3 ($(/usr/bin/python3 --version 2>&1 | cut -d' ' -f2))" tests /usr/bin/python3 -m unittest discover -s .
            ;;
        ui) run "node --test" app/ui-tests node --test ;;
        rust) run "cargo test" app/src-tauri cargo test --quiet ;;
        *) echo "unknown part: $part (python, ui, rust)"; status=1 ;;
    esac
done
exit $status
