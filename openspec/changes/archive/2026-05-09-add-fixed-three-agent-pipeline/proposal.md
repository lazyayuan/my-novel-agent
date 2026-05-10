# OpenSpec Propose: Fixed Three-Agent Novel Pipeline

## Why

The current runtime has the novel domain tools needed for outlines, ledgers, character cards, graph context, and chapter finalization, but the active agent shape is still a broad lead/teammate cockpit inherited from a coding-agent prototype. Teammates receive generic file and shell tools, tasks are treated as shared public work, and the lead prompt must carry too much responsibility for keeping planning, drafting, and finalization distinct.

The novel workflow now needs a stable production line:

- `plan_agent` turns outline, ledger, graph, and character-card context into a canonical chapter outline.
- `writer_agent` writes the chapter from the current outline, runtime character cards, and graph context.
- `finalize_agent` prepares a reviewed finalization draft without mutating story state.

This keeps the existing architecture, but narrows teammate behavior into durable writing roles with role-specific tools and safer task ownership.

## What Changes

- Add three fixed teammates: `plan_agent`, `writer_agent`, and `finalize_agent`.
- Ensure the fixed teammates exist when the REPL starts and keep them available while idle instead of shutting them down after idle timeout.
- Add Markdown-managed prompt files for the three fixed teammate roles, based on the existing prompt runtime and reusable prompt sections.
- Change task ownership semantics so `owner` may be a preassigned teammate, and fixed teammates only auto-claim pending tasks owned by themselves.
- Expose `task_update` to teammates with owner-scoped permission checks so a teammate can complete its own assigned task.
- Keep old tools registered for the existing lead/coding surface, but do not expose `bash` to fixed novel teammates.
- Keep existing tool names where possible, while applying role-based teammate dispatch restrictions for write paths.
- Add teammate-callable ledger, character-card, and graph finalization draft write tools so `finalize_agent` authors the review draft directly instead of delegating extraction to another model.
- Keep the implementation extensible, structurally clear, concise, and easy to reason about within the current root-level module layout.

## Non-Goals

- Do not remove the legacy coding tools from `s_full.py`.
- Do not expose raw Cypher or direct graph mutation to the fixed teammates.
- Do not let `finalize_agent` apply ledger, character-card, or graph mutations.
- Do not replace the existing `/finalize_apply` human review step.
- Do not rewrite story data to match any example scenario; current repository story state remains authoritative.
- Do not move implementation into `src/` or reorganize the package layout.

## Capabilities

### Modified Capabilities

- `agent-runtime`: fixed teammate lifecycle, prompt selection, role-specific tools, task ownership behavior, and teammate-safe finalization drafting.

## Impact

- Affected code: `s_full.py`, prompt files under `prompts/agents/`, prompt runtime tests, and runtime/task behavior tests if added.
- Affected specs: `agent-runtime`.
- Existing lead tools and REPL commands remain available.
- Chapter finalization remains review-before-mutation: `finalize_agent` generates `planning/finalizations/CH-###/` review files; the user still runs `/finalize_apply CH-###`.
- Runtime changes should preserve clear boundaries between orchestration, prompt behavior, task ownership, and novel-domain modules.
