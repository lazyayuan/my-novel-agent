# Tasks: add-prompt-hook-runtime

## OpenSpec

- [x] Create proposal, design, tasks, and `agent-runtime` spec artifacts.

## Implementation

- [x] Create `prompt_runtime.py` for Markdown prompt loading, front matter parsing, placeholder substitution, and dynamic section assembly.
- [x] Add prompt Markdown files under `prompts/agents/` and `prompts/sections/`.
- [x] Move lead, teammate, explore subagent, and general-purpose subagent prompt text out of `s_full.py`.
- [x] Build the lead prompt immediately before each lead model call.
- [x] Build teammate and subagent prompts from their agent Markdown files.
- [x] Create `hook_runtime.py` for `.hooks.json` loading, trust gating, matcher handling, hook command execution, and hook result aggregation.
- [x] Add `.hooks.example.json`.
- [x] Add `.hooks.json` and `.hooks.trusted` to `.gitignore`.
- [x] Wire `SessionStart`, `PreToolUse`, and `PostToolUse` into the lead agent loop only.
- [x] Preserve existing ledger and graph tool behavior.

## Tests

- [x] Add prompt runtime tests for ordered section assembly.
- [x] Add prompt runtime tests for dynamic sections.
- [x] Add prompt runtime tests for placeholder substitution and unknown placeholder failures.
- [x] Add prompt runtime tests for missing agent files, missing section files, invalid front matter, and unknown dynamic sections.
- [x] Add prompt runtime tests proving Markdown is re-read after file changes.
- [x] Add hook runtime tests for disabled-by-default trust gating.
- [x] Add hook runtime tests for matcher behavior.
- [x] Add hook runtime tests for exit codes `0`, `1`, and `2`.
- [x] Add hook runtime tests for JSON `updatedInput` and `additionalContext`.
- [x] Add hook runtime tests for timeout handling.
- [x] Run `python -m unittest tests.test_prompt_runtime -v`.
- [x] Run `python -m unittest tests.test_hook_runtime -v`.
- [x] Run `python -m unittest tests.test_novel_ledgers -v`.
- [x] Run `python -m unittest tests.test_novel_graph -v`.

## Documentation

- [x] Update `README.md` to describe prompt files and hook configuration.
- [x] Update `docs/architecture.md` to describe the prompt runtime and lead hook runtime.
- [x] Update `docs/runbook.md` with prompt editing and hook trust instructions.
- [x] Update `AGENTS.md` to keep future contributors from reintroducing hardcoded agent prompts.

## Manual Acceptance

- [x] Start `python s_full.py` from the repository root.
- [x] Confirm the lead prompt builds from Markdown.
- [x] Confirm teammate and subagent prompts build from Markdown.
- [x] Confirm the REPL still answers a basic request with hooks disabled.
- [x] Create a local `.hooks.json` plus `.hooks.trusted` and confirm `SessionStart` runs.
- [x] Confirm a `PreToolUse` hook can block a lead tool call.
- [x] Confirm a `PostToolUse` hook can inject a note into a lead tool result.
