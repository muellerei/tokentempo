# Identifiers follow the GitHub account

The bundle identifier of the app is `io.github.muellerei.tokentempo` and the collector's launchd label is `io.github.muellerei.tokentempo.collector`, replacing `io.github.tokentempo.app` and `io.github.tokentempo.collector`. The prefix rests on the GitHub account, because there is no domain of its own.

The data folder of the core (`~/Library/Application Support/tokentempo`) stays. Only the folders of the app move (`Application Support`, `WebKit`, `Caches` and `Preferences` under the app identifier). The login item hangs on the bundle identifier (`SMAppService`, see [ADR 0015](0015-the-login-item-uses-smappservice.md)) and is registered anew.

## Considered Options

**`net.muellerei`** was rejected: it rests on a domain the author does not own.

**Leaving other projects of the account at `net.muellerei`** was rejected: two prefixes in one account would be inconsistent, so they move to `io.github.muellerei` as well.

## Consequences

A rename after publication would cost every installed copy its login item and its stored settings, so it is done before the first release.
