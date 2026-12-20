# The formula ships the app prebuilt

The Homebrew formula installs the Mac app as a prebuilt `TokenTempo.app`, not as source that is built on the user's machine. The release workflow builds the app once, universal for Apple silicon and Intel, signs it ad hoc with the fixed identifier of [ADR 0016](0016-ad-hoc-signature-with-a-fixed-identifier.md), checks it with `scripts/check-app-bundle.sh`, and uploads `TokenTempo-<version>-universal.zip` next to the source archive. The formula downloads the zip as a `resource` with a fixed SHA-256 and puts the app into `libexec`; `tokentempo setup` copies it to `~/Applications` ([ADR 0023](0023-setup-is-a-command-of-the-core.md)).

[ADR 0025](0025-the-first-releases-ship-the-source-only.md) kept the zip out of the first releases; [ADR 0026](0026-licence-notices-come-from-cargo-about.md) ended that, and from `0.3.0` the zip is a release asset.

Decided on 2026-12-10, before the first release. The reasons:

- Building the app needs Rust, the Tauri command line and several minutes. Someone who installs with `brew install` should not need either.
- The formula already brings the core, so the app comes along as a second download of the same release.
- Homebrew formulae with prebuilt binaries are common for command line tools. For an app they are rarer; this one fits because the app is a small addition to a formula that exists anyway.

## Considered Options

**A developer ID with notarization** (a cask or a plain download that opens without any dialog) was rejected: it needs a paid Apple developer account, which the project does not have.

**A cask with an ad hoc signed app** was rejected. Homebrew sets the quarantine attribute on cask downloads, so the first start shows the "unidentified developer" dialog, and so does the first start after every upgrade, because a new binary is a new signature. The switch `--no-quarantine` was removed from Homebrew. This last point and the claim that only casks are quarantined are taken from reading the Homebrew source (7.0.20), not from a run on a second machine.

**A formula that builds the app from the source archive** was rejected: Rust on the user's machine, minutes of build time at every install and upgrade, and the disk space of the build folder, for an app that is the same for everyone.

**Only the zip under the releases, without the formula carrying it** was rejected: the app is useless without the core, and a manual download has no update path.

## Consequences

**Gatekeeper does not check the app.** According to the Homebrew source (7.0.20) a formula download carries no quarantine attribute, so macOS never shows the dialog and never evaluates the app. Whoever trusts the formula trusts the app, as with any formula that ships a binary. The README says so openly.

**The protection moves to the supply chain.** The formula pins the SHA-256 of the zip, and nobody reads a binary in the tap. So the workflow builds from the tag with the tracked `Cargo.lock`, with pinned actions and without a token left in the checkout, runs the build (which executes foreign build scripts) in a job with a read token and no OIDC token, publishes and signs in a second job that only handles the finished zip, and attaches a provenance attestation to the zip. `gh attestation verify TokenTempo-<version>-universal.zip --repo muellerei/tokentempo --source-ref refs/tags/v<version>` shows that the file comes from this repository, this tag and this workflow; without `--source-ref` the check would also pass for a zip built from any other ref of the repository. The formula itself does not run that check; it checks the hash.

**One universal build.** One zip serves both architectures. If the universal build should ever fail on the runner, the fallback is two zips and `on_arm`/`on_intel` in the formula.

**The signature has to survive the zip.** The workflow checks the bundle after the build and again after packing with `ditto` and unpacking, because the user gets the unpacked zip, not the build folder.
