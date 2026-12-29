#!/bin/sh
# Full baseline of the repo: scripts/check.sh [python] [ui] [rust], all parts without arguments.
# The core runs twice because /usr/bin/python3 (3.9) is the oldest interpreter it must support.
# All suites run at the same time, they share no files. Prints one summary line per suite in a fixed order,
# the full output of a failing one, and exits non-zero if any fails.
set -u
root=$(cd "$(dirname "$0")/.." && pwd)
parts=${*:-python ui rust}
status=0
count=0
pids=
out=$(mktemp -d "${TMPDIR:-/tmp}/tokentempo-check.XXXXXX") || exit 1

trap 'rm -rf "$out"' EXIT
# A shell script starts background jobs with Ctrl-C ignored, so they have to be stopped here.
trap 'kill $pids 2>/dev/null; wait; exit 130' INT TERM

start() {
    count=$((count + 1))
    printf '%s\n' "$1" > "$out/$count.label"
    dir=$2
    shift 2
    (cd "$root/$dir" && exec "$@") > "$out/$count.txt" 2>&1 &
    pids="$pids $!"
}

for part in $parts; do
    case $part in
        python)
            start "python3 ($(python3 --version 2>&1 | cut -d' ' -f2))" tests python3 -m unittest discover -s .
            start "/usr/bin/python3 ($(/usr/bin/python3 --version 2>&1 | cut -d' ' -f2))" tests /usr/bin/python3 -m unittest discover -s .
            ;;
        ui) start "node --test" app/ui-tests node --test ;;
        rust) start "cargo test" app/src-tauri cargo test --quiet ;;
        *) echo "unknown part: $part (python, ui, rust)"; status=1 ;;
    esac
done

count=0
for pid in $pids; do
    count=$((count + 1))
    label=$(cat "$out/$count.label")
    if wait "$pid"; then
        printf '%-22s ok   %s\n' "$label" "$(grep -E '^(Ran |ℹ tests |test result)' "$out/$count.txt" | head -n 1)"
    else
        printf '%-22s FAIL\n' "$label"
        cat "$out/$count.txt"
        status=1
    fi
done
exit $status
