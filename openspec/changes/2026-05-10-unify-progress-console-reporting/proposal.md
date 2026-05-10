# OpenSpec Propose: Unify Lead And Teammate Progress Console Reporting

## Why

Current runtime console output is inconsistent between lead and teammate loops and often mixes long raw tool output with coordination noise. This makes live progress tracking harder during chapter planning, writing, and finalization.

## What Changes

- Add a shared progress reporter in `s_full.py` for console-only progress updates.
- Enforce one unified message shape for lead and teammate updates:
  - `[{agent}] {phase}: {summary} -> {next_step}`
- Apply throttling and duplicate suppression so repeated identical updates are skipped in a short window.
- Keep success output compact; keep error/blocking details complete.
- Keep runtime JSONL event logging unchanged.

## Non-Goals

- No model tool schema or permission changes.
- No task workflow or chapter finalization state-machine changes.
- No subagent (`run_subagent`) progress-stream integration in this change.
- No `.logs/*.jsonl` field shape changes.

## Impact

- Affected code: `s_full.py`, `AGENTS.md`, and new progress-reporting tests.
- Affected capability: `agent-runtime` console observability.
