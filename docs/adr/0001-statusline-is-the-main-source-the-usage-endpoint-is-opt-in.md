# The statusline is the main source, the usage endpoint is opt-in

tokentempo reads the limits from the statusline JSON that Claude Code hands to its statusline command (`rate_limits`). Local sources come first and in a fixed order: the statusline, then a cache file another statusline script already filled, then the last known state. The unofficial usage endpoint is a last resort that is off by default and ships as an opt-in (`api_fallback`, `api_crosscheck`).

The statusline is official and costs nothing: Claude Code delivers the values anyway, no request is made, and no token is read. Its values are whole percent and run about one point behind, so a cache from another script (with decimals) is preferred over the endpoint when it is fresh, and no query to Anthropic is made twice. The order is documented in [data sources](../data-sources.md).

The endpoint ships because it is the only source for use outside Claude Code (claude.ai, the desktop app) and the only one without a running statusline, and because it makes the cross-check against the statusline possible. It stays off by default and comes with a notice on the terms of service, stated in the README, in `SECURITY.md` and next to the switch in the settings documentation: the endpoint is unofficial and can change without notice, it reads numbers only and starts no model request, and whoever switches it on carries the risk for their own account.

## Considered Options

**The usage endpoint as the primary source** was rejected: it is unofficial, needs the Claude Code token and costs a request per poll, where the statusline is free.

**An endpoint with a claude.ai session cookie** was rejected for privacy and because it needs configuration by the user.

**Removing the endpoint before publication** was rejected: tokentempo would lose the cross-check against the statusline and any source for sessions without a running statusline. Shipping it opt-in leaves the trade-off in the open for the user.

**Supporting app-only users** (without Claude Code) was rejected: there is no official source for them, so tokentempo needs Claude Code as a precondition.

## Consequences

Whoever never uses Claude Code gets no fresh values and no cold start. The percentages themselves cover the whole account, including claude.ai and the desktop app; only their freshness depends on Claude Code being used.

The `claude -p "/usage"` fallback that once sat between cache and endpoint was removed again, see [ADR 0002](0002-the-usage-fallback-was-removed.md).
