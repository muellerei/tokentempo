# The guard asks, never denies, and ends silently on any error

The [guard](../../GLOSSARY.md#guard), a PreToolUse hook on the `Agent` tool, answers a subagent start with nothing, a hint or a question (`permissionDecision: ask`). It never sets a model and never forbids a start (`deny`), not even at the limit. Every error, including a broken installation, ends silently with exit 0 (fail open). Without a dialog (`claude -p`) the question becomes a hint that asks the model to check first.

Extra usage or a wrongly detected window must not lock the user out, and a hook must never block Claude Code. A question keeps the decision with the person.

Decided after measuring with Claude Code 2.1.333 on 2026-11-30: with `ask` in `claude -p` (also with `bypassPermissions`) there is no dialog and the start is refused, the model only sees the reason. So the hook detects the unattended case from the environment (`CLAUDE_CODE_SESSION_ATTENDED=0`) and gives a hint instead. The measurements are in [the CLI reference](../cli.md).

## Considered Options

**`deny` at the limit** was rejected: a limit reached by extra usage, or a misread window, would block work that is still allowed.

**Failing closed on errors** was rejected: a broken guard would stop all subagent starts.

**`ask` without distinguishing dialog and no dialog** was rejected: measured, it refuses the start in `claude -p` instead of asking.

## Consequences

The guard needs the PreToolUse event for the `Agent` tool: an environment that does not pass it on runs without the guard. If an environment passes the event without the model, the model counts as unknown, so only the limit and the number of parallel runs act.
