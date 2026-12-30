# Security

## Reporting a vulnerability

If you find something that could be used to attack tokentempo or the Mac it runs on, please do not post it in a public issue. Use the private report instead: open the [Security tab](https://github.com/muellerei/tokentempo/security) of the repository and choose "Report a vulnerability". Say what you found, which macOS and Claude Code version you saw it on, and how to reproduce it. A half-written report is welcome too, and so is a "this looks odd, am I wrong?".

I read every report. I cannot promise a time for the answer.

## What tokentempo reads

tokentempo runs as you, in your login session, with no administrator rights. It writes its own files in `~/Library/Application Support/tokentempo/`, and `tokentempo setup` (which `install.sh` runs) adds its statusline entry to `~/.claude/settings.json`, a LaunchAgent and the app. The guard hook, the MCP server and the skill link are added only when you ask for them (`--guard`, `--mcp`, `--skill-link`) or by hand, as the [installation guide](docs/installation.md) describes. `setup` takes a core and a Python only if they belong to you or to root and nobody else can write them; `install.json` records the entries it writes. The [CLI guide](docs/cli.md#setup-and-teardown-install-and-remove) describes how teardown identifies its entries, including legacy statuslines.

- **Session logs: counters and metadata only.** From the Claude Code transcripts it takes only timestamps, token counts (thinking tokens included), the model, the git branch, the marker for subagents, the working directory, effort, speed, agent role, skill, MCP server, entry point, and the message and request IDs that count a response once. It never uses message text. The usage per hour, with project and branch names, stays in the data folder for 400 days, next to a copy that a broken history is restored from; the names can be switched off and removed ([usage per hour](docs/privacy.md#usage-per-hour)). To name the project of a working directory it looks for `.git` in folders inside your home and temp folders and reads at most 4 KB of a `.git` file. Next to a subagent transcript it reads `agentType` and `toolUseId` from `meta.json`, never the task description. The guard hook receives the tool call as JSON and uses only the subagent type, the requested model, the session and tool-use IDs and the working directory from it, never the task text. For the model it also reads the end of the transcript and the head of a role file, and takes only the `model` value. It logs the IDs, the subagent type, the model family and the budget level.
- **Two settings.** `cleanupPeriodDays` in Claude Code's `settings.json` says from when on all session logs were still there. With `language` on `auto`, the list of preferred languages of macOS decides the language of the output.
- **Credentials: only if you switch the usage endpoint on.** The Claude Code token is read from the Keychain entry `Claude Code-credentials`, or, if there is none, from `~/.claude/.credentials.json`, and only when the setting `api_fallback` is on. It is sent as a bearer token to the usage endpoint and nowhere else. It is never refreshed and never stored. With `api_fallback` off (the default), no code path reads it. macOS asks once for permission to read the Keychain entry.
- **Network: nothing, except that endpoint.** The only network call is `GET https://api.anthropic.com/api/oauth/usage`, made only with `api_fallback` on. The Mac app has no network connection: its content security policy allows none, and it starts only a fixed list of core calls, without a shell.
- **One command you chose.** If you had a statusline before, tokentempo runs that command (`chain_statusline_command` in `config.json`) through the shell with the statusline JSON as input and shows its output. The command comes from your own configuration.

[What is read, stored and never sent](docs/privacy.md) has the full list, and [Known limits](docs/privacy.md#known-limits) names what is not covered. Cache files listed in `shared_caches`, for instance, are read without checking owner or permissions.

## The usage endpoint and the terms of service

The endpoint is unofficial, off by default and can change without notice. Anthropic does not allow subscription tokens to be used by third-party tools. The endpoint only returns usage numbers and starts no model request, but whoever switches `api_fallback` on bears the risk for their own account. Leave it off if you are not sure; the statusline remains the main source. The same note stands next to the switch in [settings](docs/settings.md), and [data sources](docs/data-sources.md#rank-3-usage-endpoint-off) describes the request.

## What counts

These are worth a report:

- tokentempo reads or sends something outside the list above
- the token reaches a file, a log or a host other than the usage endpoint
- a setting, a file or a crafted session log makes it act when it should not, or stops it from working (for example by making a command hang)
- the guard does more than add a hint or ask before a subagent starts

## Supported versions

Only the latest release gets fixes.
