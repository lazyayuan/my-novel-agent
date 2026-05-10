# Design: Route Chapter Done To Finalize Agent

## Flow

1. User runs `/chapter_done CH-### chapters/chapter_N.md`.
2. Host validates the chapter id, verifies the path stays inside the workspace, confirms the file exists, derives the chapter hash, and checks that the path does not contradict the chapter id.
3. Host creates a `.tasks/task_*.json` item with `owner: "finalize_agent"`.
4. The fixed teammate loop auto-claims the task because it is pending, unblocked, and owned by `finalize_agent`.
5. `finalize_agent` reads the chapter, gathers required context, uses `ask_graph_explorer` for graph-backed facts, and writes ledger, character-card, and graph drafts through the existing scoped tools.
6. User reviews `planning/finalizations/CH-###/finalization.json` and runs `/finalize_apply CH-###`.

## Command Behavior

`/chapter_done` no longer calls an LLM directly and no longer writes draft files synchronously. Its output reports the created task id, owner, chapter id, and chapter path.

The command remains a host-level command. It does not become a lead tool and does not expose mutation tools.

## Prompt Removal

`prompts/agents/chapter_finalizer.md` is removed. The only active finalization authoring prompt is `prompts/agents/finalize_agent.md`.

## Tool Surface

`draft_chapter_finalization` is removed from `TOOLS` and `TOOL_HANDLERS`. Teammate finalization authoring continues through:

- `write_ledger_finalization_draft`
- `write_character_card_finalization_draft`
- `write_graph_finalization_draft`

## Guard Messaging

The next-chapter guard continues to block missing finalization. Its guidance now tells the user to run `/chapter_done` to assign `finalize_agent`, then review the generated finalization JSON and run `/finalize_apply`.
