# The app is signed ad hoc with a fixed identifier

The build signs the app ad hoc with the bundle id as its identifier (`signingIdentity: "-"` in `tauri.conf.json`, identifier `io.github.muellerei.tokentempo`). It is not notarized, so macOS keeps showing "unidentified developer".

Decided on 2026-12-07 after measuring: without a fixed identifier every binary carried `tokentempo_app-<hash>`, and the `SMAppService` entry stayed attached to the old identifier after the next build. With the fixed identifier the entry stayed active after a new build.

Signing with a developer certificate and notarizing were left out for now: there is one user, and distribution, Windows and Linux are separate decisions.

## Considered Options

**No explicit identity** (the default, an ad hoc signature with an identifier from the hash) was rejected: measured above, the login item broke with every build.

**A developer certificate with notarization** was not chosen for now, see above.

## Consequences

Whoever builds the app locally gets a working login item across builds, and the app stays unnotarized.
