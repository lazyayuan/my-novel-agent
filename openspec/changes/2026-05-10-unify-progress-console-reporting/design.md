# Design: Unify Lead And Teammate Progress Console Reporting

## Objectives

1. Keep operators aware of current execution progress in real time.
2. Prevent noisy repeated logs from flooding the terminal.
3. Expose only public progress summaries, not full internal reasoning traces.
4. Reuse one formatter across lead and teammate loops.

## Core Components

### Progress Reporter

Add a lightweight `ProgressReporter` in `s_full.py`:

- state:
  - `last_emit_ts`
  - `last_message_hash`
  - `min_interval_sec` (default 20)
- method:
  - `emit(agent, phase, summary, next_step, force=False, is_error=False, error_text="")`

Behavior:

- Skip repeated same message within throttle window.
- Allow immediate output if message content changes.
- Apply length truncation to non-error summaries.
- Keep error details full when `is_error=True`.

### Public Progress Sanitization

Add `to_public_progress(...)`:

- Input: raw summary and next step text.
- Output: sanitized progress payload with only:
  - current action summary
  - next step
- Redact sensitive words and collapse whitespace.
- Truncate only non-error branch.

## Loop Integration

Use a shared emit path in both loops:

- `agent_loop` (lead)
- `TeammateManager._loop` (fixed teammates and regular teammates)

Emit at these checkpoints:

1. loop start
2. context/inbox exploration complete
3. before model request (waiting phase)
4. tool completion
5. blocked/error states

## Compatibility

- No changes to model tool schemas.
- No changes to task ownership or workflow.
- No changes to runtime JSONL logging schema.
