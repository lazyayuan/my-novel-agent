# Architecture

## What Is Implemented

This project is currently a single-process Python novel-agent prototype with one runnable REPL, ledger and outline domain modules, a Neo4j graph domain module, a character-card domain module, a Markdown prompt runtime, a lead-loop hook runtime, a local runtime logging module, and a host-enforced chapter finalization gate.

### Runtime Entry Point

`s_full.py` is the main entrypoint. It is responsible for:

- loading environment variables from `.env`
- creating the Anthropic client
- building system prompts through the prompt runtime
- registering tool schemas and tool handlers
- validating `read_file` / `write_file` paths against the prompt-backed file source map
- running the REPL loop
- handling task, background, inbox, and teammate support utilities
- executing lead-loop hooks around tool calls
- enforcing explicit chapter finalization commands before later chapter work
- ensuring fixed teammate members (`plan_agent`, `writer_agent`, `finalize_agent`) are present at startup

`s_full.py` uses `Path.cwd()` as the workspace root, so it should be run from the repository root.

### Lead Coordinator Boundary

The lead agent is now a coordinator for the fixed novel pipeline instead of a broad coding or writing executor.

Lead model tools are narrowed to:

- story-context reads: outline, ledger brief, character name/alias ID resolution, graph-explorer delegation (`ask_graph_explorer`), and author-maintained character-card Markdown
- coordination tools: persistent task create/get/update/list, teammate list/message/broadcast, lead inbox, shutdown request, and plan approval
- local helper tools: `TodoWrite` for short coordination checklists and `load_skill` for procedural knowledge

The lead model does not receive shell, file-write, direct subagent spawning (`task`), background-command, teammate-spawn, direct task-claim, idle, or story-state mutation tools. Registered handlers remain available where already used by teammates, subagents, and host slash commands.

For chapter work, lead should create owned tasks for the fixed teammates and verify progress rather than writing chapter, outline, ledger, character-card, graph, prompt, or runtime files directly.

### Fixed Teammate Pipeline

The runtime now includes a fixed three-agent novel pipeline:

- `plan_agent`
- `writer_agent`
- `finalize_agent`

Policy is centralized in `teammate_policy.py` and applied by teammate dispatch helpers in `s_full.py`.

Key boundaries:

- fixed teammates remain available while idle and do not auto-shutdown on idle timeout
- fixed teammates auto-claim only pending tasks owned by themselves
- fixed teammates cannot auto-claim ownerless public tasks
- teammate `task_update` is owner-scoped (a teammate updates only its own tasks)
- fixed teammate tools are role-specific and exclude `bash`
- fixed teammates may call `resolve_character_ids` before ID-based character-card or graph-explorer requests
- role-specific `write_file` restrictions are enforced in dispatch:
  - `plan_agent` -> `planning/outlines/chapters/`
  - `writer_agent` -> `chapters/`
  - `finalize_agent` -> no `write_file`
- generic `read_file` and `write_file` calls are also checked against `prompts/sections/read_file_sources.md`, so allowed story file patterns are changed in one prompt section instead of duplicated in Python
- `finalize_agent` uses `draft_chapter_finalization` to create review JSON and does not apply mutations
- fixed teammates may call `ask_graph_explorer`, but they do not receive direct `graph_read_cypher`, `get_graph_context`, or `lookup_graph`

### Graph Explorer Subagent Profile

The runtime reuses the existing short-lived subagent loop with a named `graph_explorer` profile:

- prompt: `prompts/agents/graph_explorer.md`
- tools: `graph_read_cypher`
- excluded: shell, file writes/edits, graph mutation, teammate/task/background control tools

This keeps graph investigation specialized without introducing a second subagent runtime.

### Prompt Runtime

`prompt_runtime.py` assembles system prompts from Markdown files:

- `prompts/agents/*.md` for agent definitions and front matter
- `prompts/sections/*.md` for reusable prompt sections

Agent front matter declares:

- ordered `sections` for static prompt assembly
- ordered `dynamic` sections for runtime content (`tools`, `skills`, `runtime_context`)

The runtime inserts `=== DYNAMIC_BOUNDARY ===` between static and dynamic content and re-reads prompt files on each model call.

`prompts/sections/read_file_sources.md` is both agent-facing guidance and the runtime source of truth for generic file-tool path validation. `file_source_rules.py` parses only the backticked rule bullets in that section; example bullets are not treated as allowed patterns. `s_full.py` reloads these rules on each `read_file` or `write_file` call, so prompt edits take effect without restarting the REPL.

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

### Runtime Logging

`runtime_logging.py` provides local debug-level observability for the host runtime.

- Writes JSONL events under `.logs/session_<timestamp>_<pid>.jsonl`
- Enabled by default, disabled by `NOVEL_AGENT_LOG=0|false|off`
- Supports per-field string truncation via `NOVEL_AGENT_LOG_MAX_CHARS`
- Redacts sensitive field names containing `token`, `password`, `secret`, `api_key`, `auth`, `authorization`, or `credential`
- Logs REPL input flow, lead model request/response, lead tool execution, teammate model/tool/lifecycle internals, subagent model/tool internals, and chapter finalization command outcomes

Logging is best-effort and must not crash the REPL when writes fail.

### Chapter Finalization

`chapter_finalization.py` owns the host-side chapter completion state machine:

- `/chapter_done CH-### chapters/chapter_N.md` creates a review JSON under `planning/finalizations/`
- `/finalize_apply CH-###` reloads the JSON, verifies the chapter hash, revalidates actions, then applies ledger, character-card, and graph updates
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

### Outline Domain Module

`novel_outlines.py` contains story-outline loading and brief assembly. It owns:

- canonical path resolution for `planning/outlines/global.md`, `planning/outlines/volumes/VOL-###.md`, and `planning/outlines/chapters/CH-###.md`
- chapter/volume ID validation
- workspace path-safety checks
- bounded recent-chapter outline context rendering

Keep outline path rules and brief formatting here rather than in prompts or `s_full.py`.

### Graph Domain Module

`novel_graph.py` contains the Neo4j cognitive-graph implementation. It owns:

- graph connection construction from environment variables
- Neo4j constraints and indexes
- project-scoped reset using `project_id`
- GraphNode namespacing and `uid` generation
- supported node and relationship validation
- graph action preflight validation
- controlled graph update actions
- legacy structured lookup helpers inside the graph module
- graph contract rendering from source-of-truth constants
- guarded read-only Cypher validation and execution for graph exploration
- legacy writer-safe context brief rendering inside the graph module
- main timeline context through `Timeline`, `TimePoint`, and `TimeSpan`

`graph_seed.py` contains the hand-curated CH-001 graph seed, including the primary `TL-MAIN` timeline. It is deterministic seed data, not an automatic extractor.

### Character Card Domain Module

`character_cards.py` contains base-card read/update behavior. It owns:

- exact Chinese display-name and alias resolution through `resolve_character_ids(...)`
- ID-safe raw Markdown reads for `characters/base/<character_id>.md`
- dry-run action validation through `validate_character_card_updates(...)`
- staged `add`/`update` writes with full Markdown `content` via `update_character_cards(...)`
- any `Dark Vectors` or similar text remains ordinary Markdown authored content, without system semantics

Keep character-card parsing, rendering, and mutation rules here rather than in `s_full.py`.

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

`tests/test_novel_outlines.py` covers:

- canonical outline loading
- canonical-only chapter loading when legacy chapter-plan files exist
- recent-chapter limits
- chapter/volume ID validation
- workspace path-escape rejection

`tests/test_character_cards.py` covers:

- raw Markdown read behavior by requested character ID order
- Chinese display-name and alias resolution, including unresolved and ambiguous names
- invalid ID, missing card, and empty-ID read failures
- full-content dry-run validation without mutation
- staged full-content add/update success
- invalid-batch no-mutation behavior

`tests/test_prompt_runtime.py` covers:

- ordered static section assembly
- dynamic tool, skill, and runtime sections
- placeholder substitution and unknown placeholder failures
- missing agent or section failures and invalid front matter
- prompt file reload behavior
- repository agent prompts including the shared file source map where file tools are available

`tests/test_file_source_rules.py` covers:

- parsing allowed file-source patterns from `prompts/sections/read_file_sources.md`
- rejecting paths that are not declared in that section
- keeping examples from becoming implicit allow rules
- re-reading edited prompt rules for later file-tool validation

`tests/test_hook_runtime.py` covers:

- disabled-by-default trust gating
- matcher filtering
- exit codes `0`, `1`, and `2`
- JSON stdout for `updatedInput` and `additionalContext`
- timeout handling

`tests/test_runtime_logging.py` covers:

- JSONL output validity
- default enablement and env-based disablement
- recursive payload redaction
- long-string truncation
- concurrent write parseability and sequence continuity
- non-lead payload sanitization and truncation parity
- write-failure resilience without caller crashes

`tests/test_chapter_finalization.py` covers:

- CH-001 legacy baseline behavior
- forgotten finalization guard behavior
- review draft generation and stale hash detection
- apply, graph-pending, graph retry, and skip flows

`tests/test_teammate_policy.py` covers:

- lead coordinator allowlist expectations
- fixed teammate role tool policy
- owned task claim/update behavior
- role-specific write path restrictions

`tests/test_lead_tool_wiring.py` covers:

- lead model calls using the narrowed lead tool schema list
- graph explorer profile reuse of the short-lived subagent loop
- `graph_read_cypher` staying out of the global lead/fixed teammate tool list and only appearing in the graph explorer profile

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
3. Before writing or planning from factual memory, call `ask_graph_explorer(...)`.
4. Graph explorer uses `graph_read_cypher` for project-scoped data reads and approved Neo4j metadata discovery.
5. Use `resolve_character_ids(...)` when only Chinese display names or aliases are known, then use `get_character_cards(...)` only for raw role-card Markdown reads; request graph facts separately through `ask_graph_explorer(...)`.
6. Use `update_graph(...)` for explicit state, event, belief, info-gap, ledger-reference, and main timeline updates.

The REPL does not expose raw Cypher as a graph tool. Graph mutations must use controlled actions.
After chapter finalization, reviewed updates apply in this order:

1. `update_ledgers(...)`
2. `update_character_cards(...)`
3. graph `update_graph(...)` actions

If Neo4j is unavailable, the graph step remains pending and can be retried without reapplying ledgers or cards.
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

### `ask_graph_explorer`

Delegates graph-backed fact questions to the short-lived graph explorer profile. Use it for factual memory, state, cognition locks, timeline anchors, relationships, graph IDs, and ledger mappings.

Lead and fixed teammates do not receive direct `graph_read_cypher`, `get_graph_context`, or `lookup_graph`.

### `graph_read_cypher` (graph explorer only)

Executes guarded read-only Cypher with project scoping, bounded limits, approved Neo4j metadata discovery, and JSON-safe row conversion.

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
