# Tasks: route-chapter-done-to-finalize-agent

## OpenSpec

- [x] Create proposal, design, tasks, and spec artifacts for `chapter-finalization` and `agent-runtime`.

## Runtime

- [x] Add a no-write chapter reference validation helper for finalization commands.
- [x] Add a finalization task request builder that targets `owner: "finalize_agent"`.
- [x] Change `/chapter_done` to create a finalize-agent-owned task instead of generating a draft.
- [x] Remove host-side `chapter_finalizer` model call helpers.
- [x] Remove `draft_chapter_finalization` from tool handlers and schemas.
- [x] Remove `prompts/agents/chapter_finalizer.md`.
- [x] Update next-chapter guard guidance for the new routing behavior.

## Tests

- [x] Add tests for chapter reference validation without draft writes.
- [x] Add tests for finalize-agent task request content.
- [x] Add tests proving `/chapter_done` routes to task creation and not the extractor.
- [x] Add tests proving `draft_chapter_finalization` is no longer in the global tool schema.
- [x] Run `python -m unittest tests.test_chapter_finalization -v`.
- [x] Run `python -m unittest tests.test_lead_tool_wiring -v`.
- [x] Run `python -m unittest tests.test_teammate_policy -v`.
- [x] Run `python -m unittest tests.test_prompt_runtime -v`.

## Documentation

- [x] Update `AGENTS.md` chapter finalization behavior notes.
