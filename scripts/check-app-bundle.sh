#!/bin/bash
# Judges a built TokenTempo.app: fixed identifier, valid signature, both architectures, expected version, and the
# file of licence notices (always required, there is no switch: the script judges an app that is handed on).
# Usage: check-app-bundle.sh <TokenTempo.app> <version>
# Exit 0 when everything holds. Otherwise exit 1 with one line per error on stderr, so the release
# workflow and a local run say the same thing. No `set -e`: all errors are collected, not only the first.
set -u

# The bundle identifier from app/src-tauri/tauri.conf.json. Without a fixed identifier every build gets a
# new one from its hash, and the login item of the app breaks (ADR 0016).
IDENTIFIER="io.github.muellerei.tokentempo"

if [ $# -ne 2 ]; then
    echo "usage: check-app-bundle.sh <TokenTempo.app> <version>" >&2
    exit 1
fi
app="$1"
version="$2"
errors=0
fail() { echo "check-app-bundle: $*" >&2; errors=1; }

if [ ! -d "$app/Contents" ]; then
    fail "$app is not an app bundle"
    exit 1
fi

# codesign -dv writes to stderr.
details="$(codesign -dv "$app" 2>&1)"
if [ $? -ne 0 ]; then
    fail "no readable code signature on $app"
else
    if ! printf '%s\n' "$details" | grep -qx "Identifier=$IDENTIFIER"; then
        found="$(printf '%s\n' "$details" | sed -n 's/^Identifier=//p' | head -1)"
        fail "identifier is ${found:-missing}, expected $IDENTIFIER"
    fi
    if ! problem="$(codesign --verify --deep --strict "$app" 2>&1)"; then
        fail "signature does not verify: $(printf '%s' "$problem" | head -1)"
    fi
fi

programs=0
for program in "$app"/Contents/MacOS/*; do
    [ -f "$program" ] || continue
    programs=1
    archs="$(lipo -archs "$program" 2>/dev/null)"
    for arch in x86_64 arm64; do
        case " $archs " in
            *" $arch "*) ;;
            *) fail "$(basename "$program") lacks $arch (has: ${archs:-none})" ;;
        esac
    done
done
[ "$programs" -eq 1 ] || fail "no program in $app/Contents/MacOS"

actual="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist" 2>/dev/null)"
if [ "$actual" != "$version" ]; then
    fail "version is ${actual:-missing}, expected $version"
fi

# The licences of the crates in the app ask for their notices to go with the binary. The file comes into the bundle
# before Tauri signs it (bundle.resources), so a file added later breaks the signature check above.
if [ ! -s "$app/Contents/Resources/LICENSES.txt" ]; then
    fail "Contents/Resources/LICENSES.txt is missing or empty"
fi

exit "$errors"
