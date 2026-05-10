# Design: Fixed Three-Agent Novel Pipeline

## Boundary

This change adapts the existing teammate architecture into a fixed novel-writing pipeline. It does not add new novel-domain storage rules; ledgers, outlines, character cards, graph state, and chapter finalization remain owned by their existing domain modules.

Implementation should keep the current code structure clear and extensible. Prefer small helpers for role definitions, tool selection, ownership checks, and write restrictions instead of scattering role-specific conditionals throughout the teammate loop. Do not reorganize the repository or move code into `src/`.

The runtime boundary is:

- Lead creates and assigns tasks.
- Fixed teammates execute assigned tasks with role-specific tools.
- Domain modules perform validation, rendering, and reviewed state changes.
- Existing REPL finalization apply remains the only automatic mutation gateway after review.

## Fixed Teammate Lifecycle

The REPL startup path ensures these teammates exist:

- `plan_agent`
- `writer_agent`
- `finalize_agent`

If their persisted `.team/config.json` status is stale, including `working` from a previous process, startup may reset them to an available state and start fresh teammate loops.

Fixed teammates should not shut down merely because they are idle. They remain available for direct messages or owned pending tasks. Shutdown requests may still stop them explicitly.

## Prompt Files

Each fixed role uses a dedicated Markdown prompt file under `prompts/agents/`:

- `plan_agent.md`
- `writer_agent.md`
- `finalize_agent.md`

These prompts use the existing prompt runtime front matter, shared sections, placeholders, dynamic tool listing, and runtime context. They should specialize behavior without duplicating full system prompts.

Prompt responsibilities:

- `plan_agent`: load outline context, ledger brief, graph explorer facts, resolve character names when needed, and relevant runtime character cards; produce a canonical chapter outline under `planning/outlines/chapters/CH-###.md`.
- `writer_agent`: load the current volume/chapter outline, resolve character names when needed, runtime character cards, and graph explorer facts; write the chapter file under `chapters/`; delegate unclear graph-backed facts before filling factual details.
- `finalize_agent`: resolve character names when needed and generate a chapter finalization draft for human review; never apply ledger, card, or graph mutations.

## Task Ownership

The existing `owner` field becomes both a preassignment and active ownership field.

Lead may create tasks with an owner set to one of the fixed teammates. A fixed teammate auto-claims only tasks that satisfy all of:

- `status == "pending"`
- `owner == <teammate name>`
- no `blockedBy` entries

Fixed teammates do not auto-claim ownerless public tasks. This preserves compatibility with legacy generic tasks while preventing fixed roles from grabbing work intended for another role.

`claim_task` remains available but must respect ownership:

- A teammate may claim an ownerless task only if that path is explicitly allowed for that teammate kind.
- A fixed teammate may claim a task owned by itself.
- A fixed teammate must not claim a task owned by another teammate.

For the fixed pipeline, lead should create owned tasks directly instead of relying on public-task discovery.

## Teammate Task Updates

Fixed teammates need to complete their assigned tasks without requiring lead to do bookkeeping by hand. The teammate tool list exposes `task_update`, but dispatch enforces owner-scoped permission:

- A teammate may update only a task whose `owner` equals its own teammate name.
- A teammate may mark its own task `completed`.
- A teammate must not delete or reassign another teammate's task.

Dependency editing should remain conservative. If dependency mutation is exposed, it should be limited to the caller's own tasks.

## Tool Boundaries

The old tool registrations stay in `s_full.py`; this change only changes which tools are passed into fixed teammate model calls.

No fixed teammate receives `bash`.

The fixed teammate tool sets are:

### `plan_agent`

- `read_file`
- `write_file`
- `get_outline_brief`
- `get_ledger_brief`
- `ask_graph_explorer`
- `resolve_character_ids`
- `get_character_cards`
- `TodoWrite`
- `send_message`
- `claim_task`
- `task_update`
- `idle`

Write restriction: `write_file` may write only under `planning/outlines/chapters/`.

### `writer_agent`

- `read_file`
- `write_file`
- `get_outline_brief`
- `resolve_character_ids`
- `get_character_cards`
- `ask_graph_explorer`
- `TodoWrite`
- `send_message`
- `claim_task`
- `task_update`
- `idle`

Write restriction: `write_file` may write only under `chapters/`. Overwriting existing chapter files is allowed.

### `finalize_agent`

- `read_file`
- `write_ledger_finalization_draft`
- `write_character_card_finalization_draft`
- `write_graph_finalization_draft`
- `get_ledger_brief`
- `ask_graph_explorer`
- `resolve_character_ids`
- `TodoWrite`
- `send_message`
- `claim_task`
- `task_update`
- `idle`

`finalize_agent` does not receive `write_file`, `draft_chapter_finalization`, `update_ledgers`, `update_character_cards`, or `update_graph`.

## Finalization Draft Tool

The fixed teammate path exposes three scoped draft tools:

- `write_ledger_finalization_draft`
- `write_character_card_finalization_draft`
- `write_graph_finalization_draft`

Each accepts chapter id, chapter path, candidate actions, optional summary, and optional warnings. The host computes the chapter hash, validates the current combined draft, and writes review files under:

```text
planning/finalizations/CH-###/
```

The folder contains `finalization.json`, `ledger_actions.json`, `card_actions.json`, and `graph_actions.json`. The tools must not call `/finalize_apply` behavior. Users still review the JSON files and run `/finalize_apply CH-###` manually.

## Write Path Restrictions

The teammate dispatch layer enforces role-specific write restrictions even though the exposed tool name remains `write_file`.

Path validation still starts with the existing workspace escape check. Generic `read_file` and `write_file` calls are checked against the prompt-backed source map in `prompts/sections/read_file_sources.md`, which is parsed on each call so prompt rule edits and validation stay in sync. Fixed teammate role restrictions also apply:

- `plan_agent`: only `planning/outlines/chapters/`
- `writer_agent`: only `chapters/`
- `finalize_agent`: no `write_file`

This keeps the tool surface familiar while preventing fixed agents from mutating ledgers, character base cards, graph seed files, prompt files, or runtime code through generic file writes.

## Compatibility

The lead agent retains its current broad tool list unless a later change narrows it. Generic teammate behavior may remain for non-fixed teammates, but the fixed three-agent path must use the role-specific prompt and tool selection.

The implementation should keep legacy behavior readable and separable from fixed teammate behavior so future roles or tool policies can be added without rewriting the main loop.

Existing user commands remain:

- `/chapter_done`
- `/finalize_apply`
- `/finalize_retry_graph`
- `/finalize_skip`

The new fixed pipeline complements these commands rather than replacing them.
