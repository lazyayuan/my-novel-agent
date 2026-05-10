# Tasks: unify-progress-console-reporting

## OpenSpec

- [x] Create proposal/design/tasks/spec artifacts for `agent-runtime`.

## Runtime

- [x] Add `ProgressReporter` in `s_full.py` with throttling and duplicate suppression.
- [x] Add `to_public_progress(...)` sanitization helper for public console summaries.
- [x] Add unified progress emit helper used by both lead and teammate loops.
- [x] Replace ad-hoc loop console prints with unified progress progress lines.
- [x] Keep tool schemas, permissions, and task workflows unchanged.
- [x] Keep `.logs/*.jsonl` runtime logging field structure unchanged.

## Tests

- [x] Add `tests/test_progress_reporting.py`.
- [x] Cover duplicate throttling behavior.
- [x] Cover message-change early emit behavior.
- [x] Cover non-error truncation behavior.
- [x] Cover error full-text behavior.
- [x] Run `python -m unittest tests.test_progress_reporting -v`.
- [x] Run `python -m unittest tests.test_lead_loop_error_recovery -v`.
- [x] Run `python -m unittest tests.test_teammate_loop_error_recovery -v`.
- [x] Run `python -m unittest tests.test_lead_tool_wiring -v`.

## Documentation

- [x] Update `AGENTS.md` with console progress reporting behavior contract.
