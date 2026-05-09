# OpenSpec Propose: Non-Lead Agent Runtime Logging

## Why

The current runtime logging slice intentionally covers only the lead loop and host-side commands. Teammate and subagent internals were deferred, so model rounds and tool execution inside `plan_agent`, `writer_agent`, `finalize_agent`, generic teammates, and `task` subagents are not directly observable in `.logs/`.

That gap now limits debugging and postmortem analysis for the fixed three-agent pipeline. We need end-to-end runtime visibility across all non-lead agent paths while keeping logging best-effort and non-intrusive.

## What Changes

- Extend runtime event coverage from lead-only to all non-lead agent paths:
  - fixed teammates: `plan_agent`, `writer_agent`, `finalize_agent`
  - generic teammates spawned via `spawn_teammate`
  - one-shot subagents invoked via `task`
- Log non-lead model request/response events with sanitized snapshots (or compacted snapshot metadata) and usage metadata.
- Log non-lead tool start/end/error events with sanitized input/output, duration, and status, allowing compact output metadata for high-volume tools while preserving full output for designated graph evidence tools.
- Log non-lead lifecycle and coordination signals (loop start/stop, idle enter/resume, auto-claim, shutdown handling).
- Add stable per-run identifiers and agent identity fields in event payloads for traceability.

## Non-Goals

- No changes to teammate permissions, ownership, or chapter-finalization business behavior.
- No changes to hook scope; hook execution remains lead-only.
- No new REPL log browsing commands.
- No remote log shipping, indexing, rotation, or retention policy features.

## Capabilities

### Modified Capabilities

- `runtime-logging`: event coverage expands to non-lead agent internals.

## Impact

- Affected code: `s_full.py`, `runtime_logging.py`, runtime logging tests, and runtime logging documentation.
- Affected specs: `runtime-logging`.
- Existing environment controls (`NOVEL_AGENT_LOG`, `NOVEL_AGENT_LOG_MAX_CHARS`) remain unchanged.
