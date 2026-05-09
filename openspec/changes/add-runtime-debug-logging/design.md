# Design: Runtime Debug Logging

## Boundary

Runtime logs are local observability artifacts, not story state. They should help explain what the host, model loop, tools, hooks, and chapter finalization commands did during a session.

Logs must not replace existing review artifacts. `planning/finalizations/*.json` remains the human-editable source for reviewed chapter state application.

## Storage

The runtime writes JSONL files under `.logs/` with one event per line:

- `ts`: ISO timestamp.
- `epoch_ms`: millisecond timestamp.
- `session_id`: stable ID for the current REPL process.
- `seq`: monotonically increasing event number.
- `event`: short event name.
- `component`: source subsystem such as `repl`, `lead_loop`, `tool`, `hook`, or `chapter_finalization`.
- `data`: event payload after redaction and truncation.

Logging is enabled by default. `NOVEL_AGENT_LOG=0`, `false`, or `off` disables it. `NOVEL_AGENT_LOG_MAX_CHARS` overrides the default per-string truncation limit.

If logging fails, the REPL must continue and emit at most one stderr warning for the logging failure.

## Redaction And Truncation

The logger recursively sanitizes dictionaries and lists before writing:

- Field names containing `token`, `password`, `secret`, `api_key`, `auth`, `authorization`, or `credential` are replaced with a redaction marker.
- Long strings are truncated and annotated with original length.
- Non-JSON values are represented safely with `str(...)`.

The first implementation intentionally favors useful debugging over minimal logging, so prompt and tool payloads may appear after redaction and truncation.

## Event Coverage

The first implementation covers the main host path:

1. REPL session start and user input.
2. Built-in REPL commands, including chapter status and finalization commands.
3. Next-chapter guard decisions and graph-pending notices.
4. Lead model request and response metadata plus sanitized/compacted request-context snapshots (message count and hashed preview metadata).
5. Lead tool start, completion, block, error, duration, sanitized input/output, and hook notes; tool outputs may be compacted to hash+preview metadata except designated graph evidence tools that keep full output.
6. Background notifications drained into the lead loop.
7. Chapter finalizer request/response and draft validation status.
8. Finalization apply, retry, and skip outcomes.

Teammate and subagent internals are deferred; their activity is visible only when surfaced through the lead tool call result.
