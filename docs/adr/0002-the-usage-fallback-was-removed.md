# The `/usage` fallback was removed

tokentempo no longer runs `claude -p "/usage"` to read the limits. It was added on 2026-11-29 as an official source that needs no token from the keychain, and removed on 2026-12-07. It replaces nothing: the order of sources in [ADR 0001](0001-statusline-is-the-main-source-the-usage-endpoint-is-opt-in.md) is statusline, shared cache, endpoint (opt-in), last state.

Decided after measuring with claude 2.1.337: in print mode `/usage` no longer returns percentages (`rate_limits` is `null`, the text only names "What's contributing to your usage?"), `/status` is blocked there, and no subcommand returns the values. Since 2026-11-29 not a single measurement came through this path (history: 48 statusline, 17 cache, 8 endpoint, 0 `usage-probe`).

## Considered Options

**Repairing the path** was rejected: with no source behind it, it would keep dead code and a probe that costs a process start per hour.

**Keeping it as a harmless fallback** was rejected for the same reason: it never produced a value.

## Consequences

The gap for use outside Claude Code is now covered only by the opt-in endpoint. The old keys `usage_probe` and `probe_min_minutes` in `config.json` are ignored, and `last_probe_at`, `probe_error` and `probe_disabled` in `collector.json` are dropped on the next run.
