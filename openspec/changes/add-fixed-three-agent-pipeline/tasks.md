# Tasks: add-fixed-three-agent-pipeline

## OpenSpec

- [x] Create proposal, design, tasks, and `agent-runtime` spec artifacts.

## Runtime Implementation

- [x] Add startup wiring that ensures `plan_agent`, `writer_agent`, and `finalize_agent` exist.
- [x] Keep fixed teammates available while idle instead of shutting them down on idle timeout.
- [x] Reset stale fixed teammate statuses from previous processes when starting the REPL.
- [x] Add owned task creation support so lead can assign tasks directly to a teammate.
- [x] Update fixed teammate auto-claim logic to require `owner == teammate name`.
- [x] Prevent fixed teammates from auto-claiming ownerless public tasks.
- [x] Add owner-scoped teammate `task_update` dispatch.
- [x] Add owner-aware `claim_task` permission checks for fixed teammates.
- [x] Add fixed teammate role-specific tool selection with no `bash`.
- [x] Add `resolve_character_ids` to fixed teammate role-specific read tools.
- [x] Enforce role-specific `write_file` path restrictions in teammate dispatch.
- [x] Add `draft_chapter_finalization` teammate tool backed by existing chapter finalization draft behavior.
- [x] Keep role definitions, tool policy, ownership checks, and write restrictions factored into clear, extensible helpers rather than broad inline branching.

## Prompts

- [x] Add `prompts/agents/plan_agent.md`.
- [x] Add `prompts/agents/writer_agent.md`.
- [x] Add `prompts/agents/finalize_agent.md`.
- [x] Ensure the fixed prompts use existing shared sections and dynamic tool/runtime context.
- [x] Add role guidance for dark-vector use, graph-first factual lookup, cognition locks, and review-before-mutation finalization.

## Tests

- [x] Add or extend tests for fixed teammate tool lists excluding `bash`.
- [x] Add tests for owned task auto-claim behavior.
- [x] Add tests proving fixed teammates do not claim ownerless tasks.
- [x] Add tests for owner-scoped `task_update`.
- [x] Add tests for role-specific write path restrictions.
- [x] Add tests for `draft_chapter_finalization` not applying mutations.
- [x] Run `python -m unittest tests.test_prompt_runtime -v`.
- [x] Run `python -m unittest tests.test_chapter_finalization -v`.

## Documentation

- [x] Update `README.md` with the fixed three-agent workflow.
- [x] Update `docs/architecture.md` with fixed teammate runtime boundaries.
- [x] Update `docs/runbook.md` with startup, task assignment, writing, and finalization review flow.
- [x] Update `AGENTS.md` if setup, runtime assumptions, or testing expectations change.
- [x] Review the implementation for clear structure, concise control flow, and future role extensibility before marking the change complete.

## Manual Acceptance

- [x] Start `python s_full.py` and confirm the three fixed teammates are present.
- [x] Confirm fixed teammates remain idle and available after the normal idle timeout window.
- [x] Create a plan-owned task and confirm only `plan_agent` claims it.
- [ ] Create a writer-owned task and confirm `writer_agent` writes a chapter file under `chapters/`.
- [ ] Create a finalizer-owned task and confirm `finalize_agent` creates `planning/finalizations/CH-###.json`.
- [ ] Review the draft manually and run `/finalize_apply CH-###`.
