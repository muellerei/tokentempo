# The first releases ship the source only

Until the Homebrew formula for tokentempo exists, a release carries one file: the source archive `tokentempo-<version>.tar.gz`, with its SHA-256 in the notes and a provenance attestation. The release workflow still builds the app universal from the tag, checks it, packs it into a zip and checks both unpacked copies, but the zip stays on the runner. It is neither a release asset nor an artifact of the run. Whoever wants the app builds it with `app/build.sh`, as the README says.

This puts off the zip of [ADR 0024](0024-the-formula-ships-the-app-prebuilt.md). That decision still holds for the formula: the zip comes back in the release that brings the formula, together with a file that holds the licence notices of the Rust crates in the app.

[ADR 0026](0026-licence-notices-come-from-cargo-about.md) ends this decision: from `0.3.0` the zip is a second asset of the release, with the licence notices inside.

Decided on 2026-12-20, before the first release. The reasons:

- A published app binary contains code from about 260 Rust crates. Their licences (MIT, Apache-2.0, Unicode-3.0, and MPL-2.0 for five of them) ask for their notices to go with the binary. The repository has no such file yet, and the licence review of these crates was done for a release of source only.
- ADR 0024 rejected a zip that no formula carries: downloaded from the release page it gets the quarantine attribute, so the first start shows the "unidentified developer" dialog, and a manual download has no update path. The formula does not exist yet.
- Building the app in the release proves on every tag that the published source builds the app for both architectures, and it keeps the zip steps tested for the day the formula comes.

## Considered Options

**The zip in the release with a generated file of licence notices** was rejected for now. It needs a tool or a script that collects the notices from `Cargo.lock`, and it would still be the manual download that ADR 0024 rejected.

**The zip and the formula before the first release** was rejected: it delays the first release most, for an install path a beta can do without.

**The zip only as an artifact of the run** was rejected. Anyone who can read a public repository can download the artifacts of its runs, so that is a published binary as well.

**No app build in the release workflow** was rejected. A tag whose app does not build would then still be published, and the universal build and the zip checks would stay untested on the runner until the formula comes. It would save the build time of each tag run.

## Consequences

**The README stays true as it is:** the app is built locally with Rust and the Tauri command line.

**Whoever distrusts the source archive** checks it with `gh attestation verify tokentempo-<version>.tar.gz --repo muellerei/tokentempo --source-ref refs/tags/v<version>`.

**Bringing the zip back** means adding three things to the release workflow: the artifact handed from `build` to `publish`, the check of its SHA-256, and the zip as a second asset and a second subject of the attestation. The version of the workflow before this decision has all three.
