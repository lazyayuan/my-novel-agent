# Tasks: add-openviking-session-memory

## OpenSpec

- [x] Create proposal/design/tasks/spec artifacts for `agent-runtime` and `runtime-logging`.

## Runtime

- [x] Change runtime session ids to `YYYYMMDDHHMM-xxxx`.
- [x] Write logs under `.logs/YYYYMMDD/session_<session-id>.jsonl`.
- [x] Write `.logs/current.json` on session creation and session rotation.
- [x] Add local session helpers for current/list/show/new.
- [x] Replace the HTTP adapter with an embedded `ov.OpenViking(path=...)` runtime adapter.
- [x] Inject rendered `<openviking_memory>` into lead `system_prompt` once per user request.
- [x] Sync user input and final assistant text to OpenViking when memory is on.
- [x] Add `/memory status`, `/memory commit`, `/memory on`, `/memory off`.
- [x] Auto-commit on REPL exit only when memory is currently on.

## Tests

- [x] Add `tests/test_openviking_memory.py`.
- [x] Add `tests/test_lead_loop_openviking_memory.py`.
- [x] Extend `tests/test_runtime_logging.py` for daily log paths and current pointer.
- [x] Extend REPL wiring coverage for new `/session` and `/memory` commands.
- [x] Run `python -m unittest tests.test_runtime_logging -v`.
- [x] Run `python -m unittest tests.test_openviking_memory -v`.
- [x] Run `python -m unittest tests.test_lead_loop_openviking_memory -v`.
- [x] Run `python -m unittest tests.test_model_repl_wiring -v`.

## Documentation

- [x] Keep `docs/superpowers/specs/2026-05-22-openviking-session-memory-design.md` aligned if implementation scope changes.
