# Design: Non-Lead Agent Runtime Logging

## Boundary

This change extends observability only. It does not alter agent decision logic, task ownership rules, tool policy, or chapter finalization state transitions.

The logger implementation in `runtime_logging.py` keeps the same public behavior:

- same JSONL sink under `.logs/`
- same redaction rules
- same truncation behavior
- same best-effort failure policy

To support multi-threaded teammate logging reliably, write serialization is tightened so sequence assignment and line append are protected by the same lock.

All additions are wiring and payload-shape updates in runtime orchestration paths.

## Coverage Targets

The runtime must log internals for every non-lead agent execution path:

- `run_subagent(...)` (`task` tool)
- `TeammateManager._loop(...)` for:
  - fixed teammates (`plan_agent`, `writer_agent`, `finalize_agent`)
  - generic teammates spawned by `spawn_teammate`

## Event Model

To avoid inventing a second logging dialect, reuse existing event families where possible:

- `model_request`
- `model_response`
- `tool_start`
- `tool_end`

Distinguish source by payload identity fields:

- `agent_name`
- `agent_kind`: `subagent` or `teammate`
- `agent_role` (for teammates) or `agent_type` (for subagents)
- `agent_run_id` (stable within one loop/run)
- `round_index`

Add lifecycle events for non-lead loops:

- `agent_loop_start`
- `agent_idle_enter`
- `agent_idle_resume`
- `agent_auto_claim`
- `agent_shutdown`
- `agent_loop_error` (for uncaught execution failures that end the loop)

Lifecycle events use component `team` for teammate loop signals and `subagent` for one-shot subagent signals.

## Payload Depth

Non-lead model/tool payload depth matches lead logging depth, with selective compaction to reduce repeated large payloads:

- model requests log `model`, request size metadata, compact recent-context snapshot metadata, and tool count
- model responses log `stop_reason`, `usage`, and content snapshot
- tool events log sanitized input with execution status/duration and either full output or compact output metadata by policy
- graph evidence tools keep full output for auditability

Sanitization and truncation are delegated to `RuntimeLogger.sanitize(...)`.

## Reliability and Threading

Teammate loops run in background threads and may log concurrently. No extra locking is needed in call sites because `RuntimeLogger.log(...)` already serializes sequence assignment and line writes.

Logging must remain non-blocking from a product standpoint:

- failures must not crash teammate or subagent loops
- at most one warning on logging backend failure is still enforced centrally by `RuntimeLogger`

## Test Strategy

Keep test focus on runtime-logging guarantees, not full Anthropic integration:

- extend runtime logging tests for concurrent writes and parseability
- validate redaction/truncation with new non-lead payload-like objects
- add targeted unit coverage for helper-level non-lead logging payload construction where practical without network calls

Manual acceptance covers live teammate/subagent runs through `s_full.py` with real `.logs/` inspection.
