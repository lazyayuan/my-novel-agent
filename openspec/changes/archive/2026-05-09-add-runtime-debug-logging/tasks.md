# Tasks: add-runtime-debug-logging

## OpenSpec

- [x] Create proposal, design, tasks, and `runtime-logging` spec artifacts.

## Implementation

- [x] Create a runtime logging module that writes sanitized JSONL events under `.logs/`.
- [x] Add environment controls for disabling logging and configuring max string length.
- [x] Add `.logs/` to `.gitignore`.
- [x] Wire session start, REPL input, built-in commands, guard decisions, and graph-pending notices.
- [x] Wire lead model request/response and background notification logging.
- [x] Wire lead tool start/end/block/error logging with hook notes and duration.
- [x] Wire `/chapter_done`, `/finalize_apply`, `/finalize_retry_graph`, and `/finalize_skip` logging.
- [x] Keep teammate and subagent internals out of v1 except as lead tool input/output.

## Tests

- [x] Add runtime logging tests for JSONL writing and parseability.
- [x] Add runtime logging tests for default enablement and environment-variable disablement.
- [x] Add runtime logging tests for recursive redaction.
- [x] Add runtime logging tests for long-string truncation.
- [x] Add runtime logging tests proving logging failures do not crash callers.
- [x] Run `python -m unittest tests.test_runtime_logging -v`.
- [x] Run `python -m unittest tests.test_hook_runtime -v`.
- [x] Run `python -m unittest tests.test_chapter_finalization -v`.

## Documentation

- [x] Update `README.md` with runtime log location and environment controls.
- [x] Update `docs/architecture.md` with the runtime logging boundary.
- [x] Update `docs/runbook.md` with log inspection and troubleshooting notes.
- [x] Update `AGENTS.md` to mention `.logs/` as local runtime output.

## Manual Acceptance

- [x] Start `python s_full.py` and confirm `.logs/session_*.jsonl` is created.
- [x] Enter a normal query and confirm user input, model request, and model response events.
- [x] Run `/chapter_status` and confirm a REPL command event.
- [x] Run a finalization command and confirm status, ledger status, graph status, warnings, and errors are logged.
- [x] Set `NOVEL_AGENT_LOG=0`, restart the REPL, and confirm no new log file is written.
