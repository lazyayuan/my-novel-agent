# OpenSpec Propose: Narrow Lead To Coordinator

## Why

The current lead agent still inherits the broad coding-agent cockpit from the original prototype. Its prompt identifies it as a coding agent and its runtime tool list includes shell, file writes, direct story-state mutations, subagents, background commands, and teammate creation.

That broad surface makes the lead likely to complete planning, drafting, and finalization work by itself instead of routing work through the fixed novel teammates:

- `plan_agent` should own chapter planning and canonical chapter outline writes.
- `writer_agent` should own chapter drafting under `chapters/`.
- `finalize_agent` should own finalization draft generation without applying mutations.
- The lead should coordinate the pipeline, inspect context, create owned tasks, message teammates, and verify results.

The fixed three-agent pipeline already provides role-specific teammate tools and write restrictions. This change finishes that boundary by narrowing the lead into a coordinator with limited administrator and knowledge-loading capabilities.

## What Changes

- Replace the lead's broad tool exposure with a lead-specific allowlist.
- Keep the lead focused on context inspection, task creation, teammate messaging, inbox review, plan approval, and result verification.
- Allow the lead to keep `TodoWrite` for local coordination checklists and `load_skill` for loading procedural knowledge.
- Remove coding-agent identity from shared prompt text and make the lead prompt explicitly coordinator-oriented.
- Split or rewrite tasking prompt guidance so lead and teammates are not instructed to use tools they do not receive or should not use.
- Preserve fixed teammate tool policies and write restrictions.
- Preserve slash-command finalization flows, especially `/finalize_apply CH-###`, as host-level reviewed mutation gateways.

## Non-Goals

- Do not remove tool handlers or schemas from `s_full.py`; this change narrows what the lead receives.
- Do not narrow fixed teammate tools beyond the existing fixed teammate policy.
- Do not let lead directly mutate ledgers, character cards, or graph state through model tools.
- Do not introduce a dev/admin mode in this change.
- Do not replace `/chapter_done`, `/finalize_apply`, `/finalize_retry_graph`, `/finalize_skip`, or `/chapter_status`.
- Do not move code into `src/` or reorganize the package layout.

## Capabilities

### Modified Capabilities

- `agent-runtime`: lead prompt identity, lead tool selection, lead orchestration workflow, and fixed pipeline routing expectations.

## Impact

- Affected code: `s_full.py`, `teammate_policy.py` or a nearby runtime policy helper, prompt files under `prompts/`, and prompt/tool policy tests.
- Affected docs: `README.md`, `docs/architecture.md`, `docs/runbook.md`, and this OpenSpec change.
- Existing REPL commands remain available because they are host commands, not lead model tools.
- Existing fixed teammate behavior remains available and becomes the default execution path for chapter planning, writing, and finalization drafting.
