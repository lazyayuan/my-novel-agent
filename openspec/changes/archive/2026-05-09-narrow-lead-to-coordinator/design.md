# Design: Narrow Lead To Coordinator

## Overview

This change makes the lead a coordinator rather than a broad coding or writing executor. The lead may gather enough context to route work well, but the actual chapter production work should flow through fixed teammates and reviewed host commands.

The runtime should keep a clear difference between:

- registered tool handlers in `s_full.py`
- tools passed to the lead model
- tools passed to fixed teammate models
- slash commands handled by the host before the lead loop

Only the lead model tool list changes. The host may still run slash commands such as `/finalize_apply CH-###`.

## Lead Tool Policy

Add a centralized lead tool allowlist and use it for both prompt rendering and the lead model call.

Lead tools:

- `read_file`
- `get_ledger_brief`
- `get_outline_brief`
- `ask_graph_explorer`
- `resolve_character_ids`
- `get_character_cards`
- `TodoWrite`
- `load_skill`
- `task_create`
- `task_get`
- `task_update`
- `task_list`
- `list_teammates`
- `send_message`
- `read_inbox`
- `broadcast`
- `shutdown_request`
- `plan_approval`

Lead shall not receive:

- `bash`
- `write_file`
- `edit_file`
- `task`
- `background_run`
- `check_background`
- `claim_task`
- `idle`
- `spawn_teammate`
- `update_ledgers`
- `validate_character_card_updates`
- `update_character_cards`
- `init_graph_schema`
- `update_graph`
- `draft_chapter_finalization`
- `write_ledger_finalization_draft`
- `write_character_card_finalization_draft`
- `write_graph_finalization_draft`

Rationale:

- `TodoWrite` is retained only for a short local coordination checklist; persistent work still belongs in `.tasks/`.
- `load_skill` is retained for procedural guidance; it does not authorize the lead to execute teammate-owned work.
- `task`, `background_run`, `check_background`, `claim_task`, and `spawn_teammate` are withheld because they create alternate execution paths around the fixed pipeline.
- Story-state mutation tools are withheld from the lead model because reviewed mutation is handled through finalization flows.

## Prompt Changes

Remove coding identity from shared prompt sections. The shared base prompt should describe a workspace agent without telling every role it is a coding agent.

Lead prompt responsibilities:

- Interpret the user's request and identify the next fixed-pipeline step.
- Read outline, ledger, graph explorer, character-name resolution, and character-card context when it materially improves routing or verification.
- Create owned tasks for `plan_agent`, `writer_agent`, and `finalize_agent`.
- Use `blockedBy` dependencies when a writing task depends on a planning task or finalization depends on writing.
- Message teammates with concise acceptance criteria and relevant context.
- Read the lead inbox and task board to verify progress.
- Do not write chapter files, canonical outline files, ledgers, character base cards, prompt files, graph seed files, or runtime code.

Tasking prompt guidance should be role-appropriate. Lead guidance should mention `TodoWrite`, persistent task tools, teammate messaging, and plan approval. Fixed teammate guidance should remain focused on claiming and updating owned tasks.

## Default Chapter Workflow

For a user request like "write chapter N", the lead should default to:

1. Determine `CH-###`, chapter path, and volume when possible from the request and existing outline files.
2. Read relevant outline, ledger, graph explorer, character-name resolution, and character-card context.
3. Create a planning task owned by `plan_agent`.
4. Create a writing task owned by `writer_agent` with `blockedBy` set to the planning task id.
5. Create a finalization draft task owned by `finalize_agent` with `blockedBy` set to the writing task id.
6. Message the active teammate or broadcast the task chain summary.
7. Track progress through `task_list`, `read_inbox`, and `task_get`.

The lead may skip already-completed steps if existing files or task state prove they are done.

## Compatibility

Slash commands remain host behavior and are not part of the lead tool list. This preserves:

- `/chapter_done CH-### chapters/chapter_N.md`
- `/finalize_apply CH-###`
- `/finalize_retry_graph CH-###`
- `/finalize_skip CH-### <reason>`
- `/chapter_status`

Graph schema initialization and seed import are not lead model tools after this change. They can be handled by external maintenance or a future explicit admin mode.
