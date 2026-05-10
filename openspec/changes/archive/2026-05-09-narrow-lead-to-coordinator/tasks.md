# Tasks: narrow-lead-to-coordinator

## OpenSpec

- [x] Create proposal, design, tasks, and `agent-runtime` spec artifacts.

## Runtime Implementation

- [x] Add a centralized lead tool allowlist containing only the coordinator tools defined in this change.
- [x] Include `resolve_character_ids` in the lead story-context allowlist.
- [x] Use the lead allowlist for the dynamic tool section in the lead system prompt.
- [x] Use the same lead allowlist for the lead `client.messages.create(... tools=...)` call.
- [x] Keep existing registered tool handlers available for teammates, subagents, and host commands where already supported.
- [x] Ensure runtime logging reports the lead tool count from the narrowed lead tool list.

## Prompts

- [x] Remove coding-agent wording from the shared base prompt section.
- [x] Rewrite `prompts/agents/lead.md` so lead is a coordinator, not a direct executor.
- [x] Split or rewrite tasking guidance so lead gets coordinator guidance and fixed teammates get owned-task execution guidance.
- [x] Ensure prompt text does not tell lead to use `bash`, `write_file`, `edit_file`, `task`, `background_run`, `claim_task`, `idle`, or `spawn_teammate`.
- [x] Ensure prompt text explains that `TodoWrite` is for local coordination only and `.tasks/` is the persistent work queue.

## Tests

- [x] Add or extend tests proving lead prompt tool rendering uses the narrowed lead allowlist.
- [x] Add or extend tests proving lead runtime model calls receive the narrowed lead allowlist.
- [x] Add tests proving lead tools include `TodoWrite` and `load_skill`.
- [x] Add tests proving lead tools exclude `bash`, file-write tools, mutation tools, subagent/background tools, `claim_task`, `idle`, and `spawn_teammate`.
- [x] Run `python -m unittest tests.test_prompt_runtime -v`.
- [x] Run `python -m unittest tests.test_teammate_policy -v`.
- [x] Run `python -m unittest tests.test_chapter_finalization -v`.

## Documentation

- [x] Update `README.md` with the narrowed lead role and allowed lead tool categories.
- [x] Update `docs/architecture.md` with the lead/coordinator boundary.
- [x] Update `docs/runbook.md` with the default three-task chapter workflow.
- [x] Update `AGENTS.md` if runtime assumptions or testing expectations change.

## Manual Acceptance

- [x] Start `python s_full.py` and confirm the three fixed teammates are still ensured at startup.
- [x] Confirm lead prompt no longer contains "You are a coding agent".
- [x] Confirm lead available tools exclude `bash`, `write_file`, `edit_file`, `task`, `background_run`, `check_background`, `claim_task`, `idle`, and `spawn_teammate`.
- [x] Ask lead to write a chapter and confirm it creates owned tasks instead of writing chapter or outline files directly.
- [x] Confirm `/finalize_apply CH-###` remains usable as a host slash command.
