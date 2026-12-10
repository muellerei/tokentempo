# Contributing to tokentempo

Hey, thanks for stopping by. tokentempo is a small tool for people who use Claude: it shows how much of the subscription limit is used and where you are likely to land at the reset. I built it for my own use, and what makes it better is good ideas. Yours are welcome in any shape: an idea, a question, a bug report, a quick "works on my setup", a typo, a test on a Mac or a plan I don't have, some code. None of it has to be polished. Let's make it better together.

## Ways to help, no code needed

- **Tell me it works.** Even a short "works on my setup" helps. Which plan you have, whether the forecast matched your week, whether the app looked right: good or odd, I'd love to know.
- **Share an idea, even a half-baked one.** "It would be nice if…" is a perfectly good start. Tell me what you wanted to do and what got in the way, and we figure out the rest together.
- **Ask a question.** If the README or a page in `docs/` confused you, that is useful to know: it means the page needs a better sentence.
- **Report a bug.** Say what you can: your macOS and Claude Code version, what tokentempo showed and what you expected. `tokentempo doctor` prints the state of the setup and only reads. A half-filled report is welcome too. Please leave real project names, paths and branch names out of examples.
- **Fix a typo or a clumsy sentence.**

Open an [issue](https://github.com/muellerei/tokentempo/issues). No need to ask first. Write in whatever language suits you. The repository is in English, so English is a plus where you can.

## Terms

The words factor, level, band, guard and the rest are defined once, in the [glossary](GLOSSARY.md). If you add a term, define it there and link to it from the docs instead of explaining it again. The same file says how the name is spelled.

## Build and check

The core is Python, standard library only, and has to run on Python 3.9 (the `/usr/bin/python3` of macOS). The Mac app in `app/` is a Tauri shell with a plain HTML and JavaScript interface; for it you need Rust and `cargo install tauri-cli`. From a clone:

```bash
scripts/check.sh              # core under python3 and /usr/bin/python3, interface with Node, shell with Cargo
scripts/check.sh python       # only the core
```

Each part prints one line, and a failing part prints its whole output. The core's tests live in `tests/`; a single file runs with `cd tests && python3 -m unittest test_budget -v`. `./install.sh` (that is, `tokentempo setup`) installs the core from the clone, and `app/build.sh` builds and installs the app (see [app/README.md](app/README.md)). Stuck on a step? Tell me. I'd rather fix this page than have you struggle.

## What makes a change easy to merge

A few things help a pull request go in smoothly. None of them is a hurdle, and none stands in the way of an idea:

- A test that fails without your change, so we both see it works.
- A line under `[Unreleased]` in `CHANGELOG.md` when behaviour changes.
- One thought per pull request, with a short subject line in English ("Show the limit time in the app window").
- Documentation in English, with no path of your own machine in any file. The tests check both.

Not sure about any of it? Open the pull request anyway and we'll sort it out together. It doesn't need an issue first, and a change written with an AI tool is welcome too. Please run the checks and read the diff yourself before you send it.

## Things to talk about first

tokentempo reads counters and metadata, never what you wrote (see [privacy](docs/privacy.md) and [SECURITY.md](SECURITY.md) for the full list), uses only the Python standard library, and makes no network connection except the usage endpoint you switch on yourself. That is on purpose. If you have an idea that would change that, such as reading message text, adding a dependency or a new network source, or one that would make the tool a lot bigger, tell me first. It doesn't mean the idea is unwelcome. A good idea can change my mind, so open an issue and let's talk.

If you find something that could be used to attack tokentempo or the Mac it runs on, please don't post it in public. Use the repository's private security report instead (the Security tab, "Report a vulnerability").

## How we talk

Let's be kind to each other and assume good intent. Questions of any kind are welcome, and so is friendly disagreement. Unkind words, insults and personal attacks have no place here. I'll remove such comments and, if it comes to that, stop the person from writing here.

## What to expect

I read every issue and pull request, and I answer each one, starting with a thank you. I'm one person, so it can take a while. If your change goes in, I'll ask whether you'd like to be named, and then your name goes into its CHANGELOG entry and into the Thank you section below. Contributions are under the MIT license of the repository.

## Thank you

Everyone who helps and would like to be named is listed here. Thank you for helping us make tokentempo better.
