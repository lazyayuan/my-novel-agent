# Tasks: add-nonlead-runtime-logging

## OpenSpec

- [x] Create proposal, design, tasks, and `runtime-logging` spec artifacts.

## Runtime Implementation

- [x] Add non-lead logging helpers in `s_full.py` for consistent agent identity payloads.
- [x] Extend `run_subagent(...)` with lifecycle, model request/response, and tool start/end/error events.
- [x] Extend `TeammateManager._loop(...)` with lifecycle, model request/response, and tool start/end/error events.
- [x] Log idle-enter/resume, auto-claim, and shutdown transitions in teammate loops.
- [x] Ensure non-lead logs include run identifiers and round indices for traceability.
- [x] Tighten runtime logger write serialization for concurrent teammate logging reliability.
- [x] Keep hook behavior unchanged (lead-only) and preserve runtime semantics.

## Tests

- [x] Extend `tests/test_runtime_logging.py` for concurrent write parseability coverage.
- [x] Extend `tests/test_runtime_logging.py` for non-lead payload sanitization/truncation parity.
- [x] Run `python -m unittest tests.test_runtime_logging -v`.

## Documentation

- [x] Update `README.md` runtime logging section to mention non-lead coverage.
- [x] Update `docs/architecture.md` runtime logging boundary to include teammate/subagent internals.
- [x] Update `docs/runbook.md` log inspection guidance for teammate/subagent events.

## Manual Acceptance

- [ ] Start `python s_full.py` and confirm `.logs/session_*.jsonl` is created.
- [ ] Trigger one `task` subagent run and confirm subagent model/tool events are present.
- [ ] Trigger fixed teammate work and confirm teammate model/tool/lifecycle events are present.
- [ ] Set `NOVEL_AGENT_LOG=0`, restart REPL, and confirm no new log file is written.
