# Architecture

## What Is Implemented

This project is currently a single-process Python novel-agent prototype with one runnable REPL, a ledger domain module, a Neo4j graph domain module, a Markdown prompt runtime, a lead-loop hook runtime, and a host-enforced chapter finalization gate.

### Runtime Entry Point

`s_full.py` is the main entrypoint. It is responsible for:

- loading environment variables from `.env`
- creating the Anthropic client
- building system prompts through the prompt runtime
- registering tool schemas and tool handlers
- running the REPL loop
- handling task, background, inbox, and teammate support utilities
- executing lead-loop hooks around tool calls
- enforcing explicit chapter finalization commands before later chapter work

`s_full.py` uses `Path.cwd()` as the workspace root, so it should be run from the repository root.

### Prompt Runtime

`prompt_runtime.py` assembles system prompts from Markdown files:

- `prompts/agents/*.md` for agent definitions and front matter
- `prompts/sections/*.md` for reusable prompt sections

Agent front matter declares:

- ordered `sections` for static prompt assembly
- ordered `dynamic` sections for runtime content (`tools`, `skills`, `runtime_context`)

The runtime inserts `=== DYNAMIC_BOUNDARY ===` between static and dynamic content and re-reads prompt files on each model call.

### Hook Runtime

`hook_runtime.py` provides lead-loop extension points:

- `SessionStart`
- `PreToolUse`
- `PostToolUse`

Hook config is loaded from `.hooks.json`, but hook commands run only when `.hooks.trusted` exists in the workspace root.
The first implementation scopes hook execution to the lead agent loop. Teammate and subagent loops still run without hooks.

Exit code contract:

- `0` continue
- `1` block tool call
- `2` inject hook message

`PreToolUse` hooks can update tool input through JSON stdout (`updatedInput`), and both `PreToolUse`/`PostToolUse` can inject additional context.

### Chapter Finalization

`chapter_finalization.py` owns the host-side chapter completion state machine:

- `/chapter_done CH-### chapters/chapter_N.md` creates a review JSON under `planning/finalizations/`
- `/finalize_apply CH-###` reloads the JSON, verifies the chapter hash, revalidates actions, then applies ledger and graph updates
- `/finalize_retry_graph CH-###` retries graph actions after Neo4j failures
- `/finalize_skip CH-### <reason>` records an explicit skip
- `/chapter_status` shows finalized, stale, pending, skipped, and legacy-baseline chapters

The short-lived `chapter_finalizer` prompt generates candidate JSON only. It does not mutate ledgers or Neo4j directly. `CH-001` is treated as a legacy baseline because its ledgers and graph seed are already hand-curated in this repository.

### Ledger Domain Module

`novel_ledgers.py` contains the three-ledger implementation. It owns:

- ledger directory creation
- YAML front matter parsing via `PyYAML`
- Markdown section parsing and rendering
- chapter ID parsing
- ledger validation
- ID generation
- warning generation
- brief rendering
- dry-run update validation
- atomic update application

Keep story-ledger business logic here rather than growing it inside `s_full.py`.

### Graph Domain Module

`novel_graph.py` contains the Neo4j cognitive-graph implementation. It owns:

- graph connection construction from environment variables
- Neo4j constraints and indexes
- project-scoped reset using `project_id`
- GraphNode namespacing and `uid` generation
- supported node and relationship validation
- graph action preflight validation
- controlled graph update actions
- structured lookup
- writer-safe context brief rendering
- main timeline context through `Timeline`, `TimePoint`, and `TimeSpan`

`graph_seed.py` contains the hand-curated CH-001 graph seed, including the primary `TL-MAIN` timeline. It is deterministic seed data, not an automatic extractor.

### Tests

`tests/test_novel_ledgers.py` is the executable contract for the implemented ledger workflow. It covers:

- empty-ledger behavior
- active / locked / archived filtering
- age and idle calculations
- urgency sorting and truncation
- add / update / archive / lock / unlock
- atomic failure behavior
- fuse warnings and domain warnings

`tests/test_novel_graph.py` is the executable contract for the graph foundation. It covers:

- schema initialization
- project-scoped reset
- unsupported action rejection
- CH-001 seed coverage
- main timeline node, relationship, and context behavior
- context brief rendering
- optional live Neo4j smoke testing behind `RUN_NEO4J_LIVE=1`

`tests/test_prompt_runtime.py` covers:

- ordered static section assembly
- dynamic tool, skill, and runtime sections
- placeholder substitution and unknown placeholder failures
- missing agent or section failures and invalid front matter
- prompt file reload behavior

`tests/test_hook_runtime.py` covers:

- disabled-by-default trust gating
- matcher filtering
- exit codes `0`, `1`, and `2`
- JSON stdout for `updatedInput` and `additionalContext`
- timeout handling

`tests/test_chapter_finalization.py` covers:

- CH-001 legacy baseline behavior
- forgotten finalization guard behavior
- review draft generation and stale hash detection
- apply, graph-pending, graph retry, and skip flows

## Three-Ledger Workflow

The current agent contract is:

1. Before chapter planning, call `get_ledger_brief(...)`.
2. Use the brief as planning context.
3. Do not mutate ledger files directly during writing.
4. After chapter work, generate a review draft with `/chapter_done`.
5. Apply reviewed changes with `/finalize_apply`, which calls `update_ledgers(...)`.

This workflow is enforced by prompt/tool design, dedicated ledger APIs, and the chapter finalization guard.

## Neo4j Graph Workflow

The current graph contract is:

1. Initialize schema with `init_graph_schema(...)`.
2. Import deterministic CH-001 seed data with `import_graph_seed(...)`.
3. Before writing or planning from factual memory, call `get_graph_context(...)`.
4. Use `lookup_graph(...)` for bounded structured search.
5. Use `update_graph(...)` for explicit state, event, belief, info-gap, ledger-reference, and main timeline updates.

The REPL does not expose raw Cypher as a graph tool. Graph mutations must use controlled actions.
After chapter finalization, graph updates are applied from reviewed `graph_actions`; if Neo4j is unavailable, the graph step remains pending and can be retried without reapplying ledgers.
Manual `/chapter_done` drafts may include main timeline `graph_actions`; the host does not automatically extract timeline data when a file changes.

## Storage Model

Ledger files live under:

```text
ledgers/
  desire/
    active/
    locked/
    archived/
  cost/
    active/
    locked/
    archived/
  info_gap/
    active/
    locked/
    archived/
```

Type and state are inferred from the path. They are not duplicated in front matter.

Each ledger file uses Markdown with YAML front matter and fixed body sections, including:

- title
- operation note
- usage
- taboo
- operation history

Neo4j graph nodes use:

```text
(:GraphNode:<Kind> {
  uid: "<project_id>:<id>",
  project_id,
  id,
  kind
})
```

The first implemented graph layers are:

- text: `Novel`, `Volume`, `Chapter`, `Scene`
- timeline: `Timeline`, `TimePoint`, `TimeSpan`
- event: `Event`
- entity: `Character`, `Faction`, `Location`, `Item`, `Concept`, `WorldRule`
- state: `State`
- cognition: `Truth`, `Belief`, `Secret`, `InfoGap`
- operator mapping: `LedgerRef`, `Hook`, `Payoff`

## Public Ledger Tool Surface

### `get_ledger_brief`

Inputs:

- `current_chapter`
- optional `ledger_types`
- optional `include_locked`
- optional `max_items_per_type`

Behavior:

- reads active ledgers and optionally locked ledgers
- excludes archived ledgers from the planning brief
- computes age and idle based on chapter IDs
- sorts by urgency
- returns Markdown suitable for prompt context

### `update_ledgers`

Inputs:

- `chapter_id`
- `actions`

Supported operations:

- `add`
- `update`
- `archive`
- `lock`
- `unlock`

Behavior:

- validates the whole batch before mutation
- avoids partial application on hard validation failure
- returns `ok`, `applied`, `created_ids`, `warnings`, and `errors`

### `validate_ledger_updates` (host preflight)

Inputs:

- `chapter_id`
- `actions`

Behavior:

- runs the same action-shape and domain validation as `update_ledgers`
- plans IDs and warning output without writing ledger files
- returns `ok`, `planned`, `created_ids`, `warnings`, and `errors`

## Public Graph Tool Surface

### `init_graph_schema`

Creates constraints and indexes. If `reset_project=true`, it deletes only nodes with the configured `project_id`.

### `import_graph_seed`

Imports the hand-curated CH-001 graph seed. If `reset_project=true`, it first performs project-scoped reset.

### `get_graph_context`

Inputs:

- `current_chapter`
- optional `scene_id`
- optional `character_ids`
- optional `ledger_ids`
- optional `max_events`

Behavior:

- returns Markdown grouped by timeline, chapter context, current states, cognition locks, causal threads, and ledger mappings
- does not return raw Cypher or the full graph

### `lookup_graph`

Runs bounded structured lookup by kind, IDs, text, or chapter.

### `update_graph`

Applies controlled graph actions:

- `upsert_node`
- `upsert_relationship`
- `replace_current_state`
- `record_belief`
- `record_info_gap`
- `link_ledger_ref`

Timeline updates use the existing `upsert_node` and `upsert_relationship` actions with `Timeline`, `TimePoint`, `TimeSpan`, and supported timeline relationship types.

### `validate_graph_actions` (host preflight)

Behavior:

- validates controlled graph action types and required fields
- does not open a Neo4j session or write graph data
- returns `ok`, `planned`, and `errors`

## Current Boundaries

The repository includes broader design documents for:

- a four-agent matrix
- richer novel-planning systems
- automatic graph extraction
- Evidence nodes and Evidence enforcement

The implemented graph slice is the controlled Neo4j core plus CH-001 seed and a main timeline layer. Automatic chapter extraction, Evidence nodes, and background graph agents are not implemented yet.

## Working Rule Of Thumb

When code and long-form design docs disagree, prefer:

1. the current code
2. the tests
3. the OpenSpec change artifacts

Use the large design docs as roadmap material, not as proof that a feature already exists.
