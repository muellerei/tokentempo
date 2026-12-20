# Licence notices come from cargo-about

Every app the release workflow builds carries the file `Contents/Resources/LICENSES.txt`. It starts with the licence of this repository and goes on with the licence text and the project of every Rust crate that is built into the app. It is made on every build by `cargo-about` (fixed version 0.9.3, installed in the job `build` only, never on a user's machine) from `app/src-tauri/Cargo.lock`, and it is not in the repository. The settings and the template are: `app/src-tauri/about.toml` and `app/src-tauri/about.hbs`. `scripts/check-licence-notices.py` judges the result, and `scripts/check-app-bundle.sh` demands the file in every bundle it looks at.

Decided on 2026-12-20, to end the reason of [ADR 0025](0025-the-first-releases-ship-the-source-only.md) against a published binary. MIT, Apache-2.0, Unicode-3.0, BSD and Zlib ask for the copyright notice and the licence text to go with a binary, and MPL-2.0 (five crates) asks to tell where the source is. The reasons for this way:

- The crates are the part that changes without anyone looking: the next `cargo update` brings other crates and other texts. A file kept by hand would drift; one made from the lock file does not.
- The hard part is the licence of a crate with several parts (`Apache-2.0 OR MIT`, `Apache-2.0 AND MIT`), and texts missing in the published package. A tool that does exactly this is the reason for the dependency. It runs only in the job `build`, which runs foreign code anyway.

## What the tool does and what it does not

Measured with 0.9.3 on the 245 crates of the build graph of both macOS targets:

- `--fail` stops at a licence that is not on the list in `about.toml`. That list is the one place for the allowed licences, and it names only licences that occur in the graph. A probe with `Unicode-3.0` taken off the list ends with exit code 1.
- `--fail` does not stop at a text it did not find. For 22 crates the tool found no licence text from the source of the crate for at least one part of the licence and wrote the model text with `<year>` and `<copyright holders>`, exit code 0. That is no notice of anyone's copyright. `scripts/check-licence-notices.py` closes this gap: every part that is needed (one of `A OR B`, both of `A AND B`) needs a text from the crate's own source, and no placeholder may be in the file.
- The tool reads only files with a known extension (`LICENSE_MIT` has none), takes the MIT half of `X OR MIT` first, and has no setting for either. So the 22 crates have an entry `clarify` in `about.toml`: a licence file from the published package of the crate, or, where the package has none, from the repository of the crate at the commit the package was built from, with the SHA-256 of the file. The reason of each crate stands above its entry.
- When a crate changes its version and its file with it, the checksum no longer fits, the tool warns and falls back to the placeholder, and the check stops the release. The entry is then looked at again by hand. The entries are the one part kept by hand; the set of crates and all other texts are derived.

Two entries are a decision, not a fact of the tool. The licence texts of the `objc2` family were added to its repository only after the versions in the lock file, so the entries pin a later commit of that repository (`override-git-commit`); the text there names 2026 as the year. `dunce` is offered under `CC0-1.0 OR MIT-0 OR Apache-2.0` and carries only the CC0 text, so CC0 is allowed for this one crate and not on the global list.

## Considered Options

**A generated file with `cargo-about`** was chosen.

**A script of our own** (Python, standard library, `cargo metadata` and the licence files from the sources of the crates) was rejected. It needs no dependency, but it would have to handle missing files, `OR` and `AND` and notice files itself, and a mistake there is a legal mistake. The tool already does this, and the part it gets wrong is caught by a check that is smaller than the script would be.

**Only a list** (name, version, licence, link) was rejected: MIT and Apache-2.0 ask for the licence text, and a list gives none.

**A file kept by hand in the repository** was rejected for the reason in the first list above.

**`clarify` with a checksum for every crate** was rejected. It would pin 245 texts by hand for the sake of 22.

## Consequences

**A local build (`app/build.sh`) has no notices.** That app is not handed on. The release passes the resource per `cargo tauri build --config`, so `tauri.conf.json` stays without it; the map form puts the file at `Contents/Resources/LICENSES.txt` (the list form would put a file from outside the project under `_up_/`).

**The file comes before the signature.** Resources are sealed by the signature; a file added to the bundle later breaks `codesign --verify --deep --strict`.

**A new crate with a licence outside the list lets the release fail.** That is a finding to look at, not to wave through.

**The job `build` grows** by the installation of `cargo-about` (about one minute on a developer machine) and the generation (about ten seconds).

**Other things in the app** (the files of `app/ui` and the icons) are the repository's own; a foreign file there would need its notice at the top of the file, next to the own licence.
