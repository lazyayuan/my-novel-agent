# AGENTS.md
##重要
除了代码 都必须用中文
## Project Summary

This repository is a Python 3.9+ novel-agent prototype centered on a single runnable REPL in `s_full.py`, dedicated ledger/outline/character-card domain modules in `novel_ledgers.py`, `novel_outlines.py`, and `character_cards.py`, a Neo4j graph domain module in `novel_graph.py`, and a Markdown-driven prompt, lead-hook runtime, chapter finalization gate runtime, and local runtime logging module.

The current implemented product slice is the "three-ledger loop":

- desire ledgers
- cost ledgers
- info-gap ledgers

The second implemented slice is the Neo4j graph core:

- project-scoped graph schema and reset
- controlled graph update actions
- structured graph lookup
- writer-safe graph context briefs
- main timeline anchors
- hand-curated CH-001 graph seed

The third implemented slice is the prompt and hook runtime:

- Markdown-managed prompts for lead, teammate, and subagent roles
- dynamic prompt assembly with runtime tool, skill, and context sections
- lead-only local hook execution for `SessionStart`, `PreToolUse`, and `PostToolUse`

The fourth implemented slice is the chapter finalization gate:

- explicit `/chapter_done` review draft generation
- reviewed `/finalize_apply` ledger, character-card, and graph application
- stale chapter hash detection
- next-chapter guard for forgotten finalization
- graph-pending retry after Neo4j failures

The fifth implemented slice is the outline and character-card assembly layer:

- canonical global/volume/chapter outline loading with legacy chapter-plan fallback
- base character card parsing and required-section validation
- chapter runtime character-card rendering from outline + ledger + graph context
- reviewed character card actions in chapter finalization drafts

The sixth implemented slice is the fixed three-agent teammate pipeline:

- startup-enforced `plan_agent`, `writer_agent`, and `finalize_agent`
- narrowed lead coordinator tool surface for routing, context inspection, and teammate verification
- graph-explorer delegation for uncertain graph-backed facts without exposing raw Cypher to lead or fixed teammates
- owner-scoped task claiming/updating for fixed teammates
- role-specific teammate tool lists with no `bash`
- role-specific write restrictions for planning and chapter draft paths
- teammate finalization draft generation without mutation apply

The seventh implemented slice is the non-lead runtime logging extension:

- teammate internal model/tool/lifecycle event logging
- subagent internal model/tool event logging
- non-lead payload depth parity with lead logging
- concurrent logger write serialization for teammate thread safety

The eighth implemented slice is the graph-explorer subagent profile:

- `ask_graph_explorer` as the public delegation tool for lead and fixed teammates
- dedicated `prompts/agents/graph_explorer.md` specialist prompt
- guarded read-only `graph_read_cypher` and generated graph contract context in the delegation packet
- reuse of the existing short-lived subagent loop rather than adding a persistent teammate

The codebase uses:

- `anthropic` for the model client
- `python-dotenv` for local environment loading
- `PyYAML` for ledger front matter parsing and prompt front matter parsing
- `neo4j` for graph database access
- `unittest` for test coverage

`src/` exists but is currently unused. The real implementation lives in root-level Python files.

## Important Files

- `s_full.py`
  - Main entrypoint and REPL.
  - Owns tool registration, Anthropic loop, task/team/background helpers, and runtime wiring for prompt/hook systems.
  - Uses `Path.cwd()` as the workspace root, so run it from the repository root.
- `prompt_runtime.py`
  - Owns Markdown prompt loading, front matter parsing, dynamic section assembly, and placeholder rendering.
  - Prompt behavior belongs in `prompts/`, not hardcoded strings in `s_full.py`.
- `hook_runtime.py`
  - Owns `.hooks.json` loading, trust gating, matcher filtering, hook command execution, and hook result handling.
  - Keep hook semantics here, not scattered across the REPL loop.
- `chapter_finalization.py`
  - Owns explicit chapter completion status, review JSON generation, hash checks, apply/retry/skip behavior, and next-chapter guard logic.
  - Keep chapter finalization state-machine behavior here, not in prompts or ad hoc REPL branches.
- `runtime_logging.py`
  - Owns local JSONL event logging, environment toggles, redaction, truncation, and best-effort write semantics.
  - Keep runtime observability and payload sanitization behavior here, not scattered across feature modules.
- `novel_ledgers.py`
  - Owns ledger storage rules, Markdown/YAML parsing, validation, dry-run validation, ID generation, warnings, brief rendering, and update application.
  - Keep ledger business logic here, not in `s_full.py`.
- `novel_outlines.py`
  - Owns canonical outline path resolution, chapter/volume id validation, workspace path-safety checks, legacy chapter-plan fallback loading, and outline brief rendering.
  - Keep outline path and rendering rules here, not in `s_full.py`.
- `novel_graph.py`
  - Owns Neo4j connection/config, schema initialization, project-scoped reset, controlled graph updates, action preflight, structured lookup, main timeline support, and context brief rendering.
  - Keep graph business logic here, not in `s_full.py`.
- `character_cards.py`
  - Owns base character-card parsing/validation, runtime card rendering, dry-run reviewed update validation, staged card update application, and chapter-scoped evolution history writes.
  - Keep character-card business logic here, not in `s_full.py`.
- `teammate_policy.py`
  - Owns lead and fixed teammate tool policy, fixed teammate role definitions, ownership checks, and write-path restrictions.
  - Keep fixed pipeline policy here rather than broad inline branching in the teammate loop.
- `graph_seed.py`
  - Hand-curated CH-001 graph seed data, including the primary `TL-MAIN` timeline.
  - This is deterministic seed data, not an automatic extractor.
- `prompts/`
  - Committed prompt definitions for lead, fixed teammate, generic teammate, and subagent roles plus reusable prompt sections.
- `prompts/agents/graph_explorer.md`
  - Specialist short-lived graph investigation prompt used by `ask_graph_explorer`.
- `.hooks.example.json`
  - Reference hook config shape for local `.hooks.json`.
- `tests/test_prompt_runtime.py`
  - Regression suite for prompt assembly order, placeholder validation, dynamic sections, and file reload behavior.
- `tests/test_hook_runtime.py`
  - Regression suite for hook trust gating, matcher handling, exit-code semantics, JSON stdout handling, and timeout behavior.
- `tests/test_novel_ledgers.py`
  - Main regression suite for ledger behavior.
  - Treat these tests as the executable contract for current ledger features.
- `tests/test_novel_graph.py`
  - Regression suite for graph schema/reset, action validation, seed coverage, and guarded read-only Cypher behavior.
- `tests/test_novel_outlines.py`
  - Regression suite for canonical outline loading, legacy chapter-plan fallback, recent chapter limits, invalid ids, and path escape rejection.
- `tests/test_character_cards.py`
  - Regression suite for base-card validation, runtime card rendering, dark-vector constraints, dry-run review, staged apply, and invalid-batch no-mutation behavior.
- `tests/test_chapter_finalization.py`
  - Regression suite for chapter finalization drafts, stale detection, guard behavior, ledger/card/graph apply order, graph pending, retry, and skip.
- `tests/test_runtime_logging.py`
  - Regression suite for JSONL logging, env toggles, recursive redaction, truncation, and write-failure resilience.
- `tests/test_teammate_policy.py`
  - Regression suite for fixed teammate tool policy, owned task behavior, owner-scoped updates, and write restrictions.
- `tests/test_lead_tool_wiring.py`
  - Regression suite for narrowed lead model tool wiring and graph-explorer profile boundaries.
- `docs/architecture.md`
  - Human-facing summary of the implemented architecture.
- `docs/runbook.md`
  - Setup, smoke-test, and troubleshooting guide for this repo.
- `openspec/changes/add-three-ledger-loop/`
  - Source of truth for the implemented ledger change: proposal, design, spec, and tasks.
- `openspec/changes/add-neo4j-graph-core/`
  - Source of truth for the implemented graph core change.
- `openspec/changes/add-main-timeline-layer/`
  - Source of truth for the implemented main timeline layer.
- `openspec/changes/add-prompt-hook-runtime/`
  - Source of truth for Markdown prompt runtime and lead hook runtime behavior.
- `openspec/changes/add-chapter-finalization-gate/`
  - Source of truth for explicit chapter completion, review-before-mutation, guard, and graph retry behavior.
- `openspec/changes/add-character-card-outline-system/`
  - Source of truth for outline authority, character-card runtime assembly, reviewed card updates, and finalization integration.
- `openspec/changes/add-fixed-three-agent-pipeline/`
  - Source of truth for startup-enforced fixed teammates, owner-scoped teammate tasks, and role-specific teammate tool boundaries.
- `openspec/changes/add-runtime-debug-logging/`
  - Source of truth for base runtime logging behavior and lead-loop observability.
- `openspec/changes/add-nonlead-runtime-logging/`
  - Source of truth for teammate/subagent runtime logging coverage and non-lead payload parity.
- `openspec/changes/narrow-lead-to-coordinator/`
  - Source of truth for the lead coordinator allowlist and fixed-pipeline routing expectations.
- `openspec/changes/add-graph-explorer-subagent/`
  - Source of truth for graph-explorer delegation, guarded read-only Cypher, and graph contract rendering.
- `design/`
  - Product and architecture notes, including the broader novel-agent vision and future graph/ledger directions.

## Setup and Run

Create and activate a virtual environment, then install in editable mode:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

Run the agent:

```powershell
python s_full.py
```

Run tests:

```powershell
python -m unittest tests.test_prompt_runtime -v
python -m unittest tests.test_hook_runtime -v
python -m unittest tests.test_runtime_logging -v
python -m unittest tests.test_novel_ledgers -v
python -m unittest tests.test_novel_outlines -v
python -m unittest tests.test_novel_graph -v
python -m unittest tests.test_character_cards -v
python -m unittest tests.test_chapter_finalization -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
```

## Environment and Runtime

- `.env` is loaded automatically by `s_full.py`.
- `MODEL_ID` must be set.
- `ANTHROPIC_BASE_URL` is optional.
- If `ANTHROPIC_BASE_URL` is set, `s_full.py` clears `ANTHROPIC_AUTH_TOKEN` before building the client.
- Graph tools read `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`, and `NEO4J_PROJECT_ID`.
- Runtime logging reads `NOVEL_AGENT_LOG` and `NOVEL_AGENT_LOG_MAX_CHARS`.
- Do not hardcode Neo4j passwords in tracked files.
- The lead model receives only coordinator tools: read-only story context, `ask_graph_explorer`, persistent task board, teammate messaging, inbox, plan approval, `TodoWrite`, and `load_skill`.
- The lead model does not receive shell, file-write, direct subagent spawning, background-command, teammate-spawn, direct task-claim, idle, guarded read-only Cypher, or story-state mutation tools.

The app creates or uses these support directories:

- `.tasks/`
- `.team/`
- `.transcripts/`
- `.logs/`

Avoid committing generated runtime artifacts from those support directories unless the user explicitly wants them versioned.

Hook runtime files:

- `.hooks.json` is local config and should not be committed.
- `.hooks.trusted` is a local trust marker and should not be committed.
- `.hooks.example.json` is tracked as a reference template.

`ledgers/` is different: it is project story-state data created by the ledger tools and may be intentionally committed once the project starts using it.

`planning/finalizations/` contains chapter finalization review drafts. These are project workflow artifacts, not disposable caches.

## Ledger Rules

When changing ledger behavior, preserve these invariants unless the spec is intentionally changing:

- Ledger files live under `ledgers/<type>/<state>/`.
- Supported types: `desire`, `cost`, `info_gap`
- Supported states: `active`, `locked`, `archived`
- ID prefixes must match ledger type:
  - `DES-*`
  - `COST-*`
  - `INFO-*`
- Chapter IDs are expected in `CH-###` style.
- Front matter is YAML and must include:
  - `id`
  - `created_chapter`
  - `last_touched_chapter`
  - `graph_refs`
  - `linked`
  - `exposure_policy`
- `get_ledger_brief(...)` is the planning read path.
- `validate_ledger_updates(...)` is the non-mutating review/preflight path.
- `update_ledgers(...)` is the mutation path.

Do not add new ledger mutations by editing files directly from agent code when the tool path should be used instead.

## Outline Rules

When changing outline behavior, preserve these invariants unless the spec is intentionally changing:

- Canonical outline files live under:
  - `planning/outlines/global.md`
  - `planning/outlines/volumes/<VOL-ID>.md`
  - `planning/outlines/chapters/<CH-ID>.md`
- Chapter IDs must be validated in `CH-###` format.
- Volume IDs must be validated in `VOL-###` format.
- Outline path resolution must reject workspace path escape attempts.
- Legacy `planning/chapter_N_plan.md` files are read-only fallback and should not be auto-rewritten.
- `get_outline_brief(...)` is the read path for planning/writing outline context.

## Character Card Rules

When changing character card behavior, preserve these invariants unless the spec is intentionally changing:

- Base cards live under `characters/base/<character_id>.md`.
- Base cards require front matter identity fields and required behavior sections.
- Runtime cards are assembled on demand and are not persisted by default.
- Dark vectors must stay constrained to private motive/subtext guidance and must not override graph facts or cognition locks.
- `validate_character_card_updates(...)` is the non-mutating review/preflight path.
- `update_character_cards(...)` is the reviewed mutation path.
- Character card updates should only happen through reviewed flows (for example chapter finalization apply), not by ad hoc direct file mutation.

## Graph Rules

When changing graph behavior, preserve these invariants unless the spec is intentionally changing:

- Every graph node must have `GraphNode`, `project_id`, `id`, `kind`, and `uid`.
- `uid` must be `"{project_id}:{id}"`.
- Project reset must only delete `GraphNode` nodes with the configured `project_id`.
- Raw Cypher mutation tools must not be exposed to the REPL.
- Supported graph mutations must go through `update_graph(...)` controlled actions.
- Use `validate_graph_actions(...)` for non-mutating graph action preflight before reviewed application.
- Graph fact reads for lead and fixed teammates must go through `ask_graph_explorer`.
- `graph_read_cypher` is only exposed inside the graph explorer profile.
- `get_graph_context(...)` and `lookup_graph(...)` are not public model tools for lead, fixed teammates, or graph explorer.
- Timeline v1 is main timeline only: `Timeline`, `TimePoint`, `TimeSpan`, and relationships such as `HAS_TIMEPOINT` / `AT_TIME`.
- CH-001 seed data belongs in `graph_seed.py`; automatic extraction and Evidence nodes are not implemented yet.

## Chapter Finalization Rules

When changing chapter finalization behavior, preserve these invariants unless the spec is intentionally changing:

- `/chapter_done CH-### chapters/chapter_N.md` creates or replaces `planning/finalizations/CH-###.json`.
- `/finalize_apply CH-###` must reload the JSON, verify the chapter hash, revalidate ledger/card/graph actions, and only then mutate state.
- If the chapter file changed after draft generation, apply must refuse and mark the draft stale.
- CH-001 is a legacy baseline unless an explicit finalization draft exists.
- Missing `card_actions` in legacy drafts must be treated as an empty list.
- Apply order is ledgers, then character cards, then graph actions.
- Graph-pending finalizations do not block the next chapter after ledger and character-card updates have applied.
- Candidate finalization JSON may be edited by humans, so apply must never trust earlier in-memory validation.

## Editing Guidance

- Keep `s_full.py` focused on orchestration, tool wiring, prompt behavior, and REPL flow.
- Keep static prompt content in `prompts/agents/*.md` and `prompts/sections/*.md`.
- Do not reintroduce hardcoded lead/teammate/subagent system prompts in Python unless the spec explicitly requires it.
- Keep parsing, validation, formatting, and ledger state transitions in `novel_ledgers.py`.
- Keep outline path validation and brief rendering in `novel_outlines.py`.
- Keep Neo4j schema, validation, update actions, graph contract rendering, and guarded read-only Cypher behavior in `novel_graph.py`.
- Keep base-card parsing, runtime rendering, and reviewed mutation logic in `character_cards.py`.
- Keep hook trust, matcher, and exit-code semantics in `hook_runtime.py`.
- Keep chapter completion state, stale checks, and next-chapter guard behavior in `chapter_finalization.py`.
- Prefer small targeted edits over broad rewrites.
- Do not move the codebase into `src/` or reorganize packaging unless the user explicitly asks for that refactor.
- The design docs include future-state ideas that are broader than the implemented code. Treat `openspec/changes/add-three-ledger-loop/` plus the tests as the closest thing to the current contract.
- Keep `README.md`, `docs/architecture.md`, and `docs/runbook.md` aligned with the actual shipped behavior when you change setup, runtime assumptions, or ledger workflow.

## Testing Expectations

Run `python -m unittest tests.test_novel_ledgers -v` after any change to:

- `novel_ledgers.py`
- ledger tool registration in `s_full.py`
- ledger-related prompts or schemas

If you change REPL startup or Anthropic integration, do a quick manual `python s_full.py` smoke test when practical.

Run `python -m unittest tests.test_novel_graph -v` after any change to:

- `novel_graph.py`
- `graph_seed.py`
- graph tool registration in `s_full.py`
- graph-related prompts or schemas

Run `python -m unittest tests.test_novel_outlines -v` after any change to:

- `novel_outlines.py`
- outline tool registration in `s_full.py`
- outline-related prompts or schemas

Run `python -m unittest tests.test_character_cards -v` after any change to:

- `character_cards.py`
- character-card tool registration in `s_full.py`
- character-card-related prompts or schemas

Run `python -m unittest tests.test_prompt_runtime -v` after any change to:

- `prompt_runtime.py`
- files under `prompts/`
- prompt assembly wiring in `s_full.py`

Run `python -m unittest tests.test_hook_runtime -v` after any change to:

- `hook_runtime.py`
- lead-loop hook wiring in `s_full.py`
- hook config contract examples

Run `python -m unittest tests.test_chapter_finalization -v` after any change to:

- `chapter_finalization.py`
- chapter finalization prompt files
- finalization REPL command wiring in `s_full.py`
- ledger, character-card, or graph dry-run behavior used by finalization

Run `python -m unittest tests.test_runtime_logging -v` after any change to:

- `runtime_logging.py`
- runtime logging wiring in `s_full.py`
- runtime logging environment toggle behavior

Run `python -m unittest tests.test_teammate_policy -v` and `python -m unittest tests.test_lead_tool_wiring -v` after any change to:

- lead tool allowlists or model-call tool selection in `s_full.py`
- fixed teammate tool policy in `teammate_policy.py`
- graph-explorer profile wiring or tool exposure boundaries

Only run the live Neo4j smoke test when explicitly needed:

```powershell
$env:RUN_NEO4J_LIVE='1'
python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

## OpenSpec Workflow

For behavior changes, read the matching OpenSpec artifacts before editing code:

- `openspec/changes/add-three-ledger-loop/proposal.md`
- `openspec/changes/add-three-ledger-loop/design.md`
- `openspec/changes/add-three-ledger-loop/specs/novel-ledgers/spec.md`
- `openspec/changes/add-three-ledger-loop/tasks.md`
- `openspec/changes/add-neo4j-graph-core/proposal.md`
- `openspec/changes/add-neo4j-graph-core/design.md`
- `openspec/changes/add-neo4j-graph-core/specs/novel-graph/spec.md`
- `openspec/changes/add-neo4j-graph-core/tasks.md`
- `openspec/changes/add-main-timeline-layer/proposal.md`
- `openspec/changes/add-main-timeline-layer/design.md`
- `openspec/changes/add-main-timeline-layer/specs/novel-graph/spec.md`
- `openspec/changes/add-main-timeline-layer/specs/chapter-finalization/spec.md`
- `openspec/changes/add-main-timeline-layer/tasks.md`
- `openspec/changes/add-prompt-hook-runtime/proposal.md`
- `openspec/changes/add-prompt-hook-runtime/design.md`
- `openspec/changes/add-prompt-hook-runtime/specs/agent-runtime/spec.md`
- `openspec/changes/add-prompt-hook-runtime/tasks.md`
- `openspec/changes/add-runtime-debug-logging/proposal.md`
- `openspec/changes/add-runtime-debug-logging/design.md`
- `openspec/changes/add-runtime-debug-logging/specs/runtime-logging/spec.md`
- `openspec/changes/add-runtime-debug-logging/tasks.md`
- `openspec/changes/add-fixed-three-agent-pipeline/proposal.md`
- `openspec/changes/add-fixed-three-agent-pipeline/design.md`
- `openspec/changes/add-fixed-three-agent-pipeline/specs/agent-runtime/spec.md`
- `openspec/changes/add-fixed-three-agent-pipeline/tasks.md`
- `openspec/changes/add-nonlead-runtime-logging/proposal.md`
- `openspec/changes/add-nonlead-runtime-logging/design.md`
- `openspec/changes/add-nonlead-runtime-logging/specs/runtime-logging/spec.md`
- `openspec/changes/add-nonlead-runtime-logging/tasks.md`
- `openspec/changes/narrow-lead-to-coordinator/proposal.md`
- `openspec/changes/narrow-lead-to-coordinator/design.md`
- `openspec/changes/narrow-lead-to-coordinator/specs/agent-runtime/spec.md`
- `openspec/changes/narrow-lead-to-coordinator/tasks.md`
- `openspec/changes/add-graph-explorer-subagent/proposal.md`
- `openspec/changes/add-graph-explorer-subagent/design.md`
- `openspec/changes/add-graph-explorer-subagent/specs/agent-runtime/spec.md`
- `openspec/changes/add-graph-explorer-subagent/specs/novel-graph/spec.md`
- `openspec/changes/add-graph-explorer-subagent/tasks.md`
- `openspec/changes/add-character-card-outline-system/proposal.md`
- `openspec/changes/add-character-card-outline-system/design.md`
- `openspec/changes/add-character-card-outline-system/specs/story-outlines/spec.md`
- `openspec/changes/add-character-card-outline-system/specs/character-cards/spec.md`
- `openspec/changes/add-character-card-outline-system/tasks.md`
- `openspec/changes/add-chapter-finalization-gate/proposal.md`
- `openspec/changes/add-chapter-finalization-gate/design.md`
- `openspec/changes/add-chapter-finalization-gate/specs/chapter-finalization/spec.md`
- `openspec/changes/add-chapter-finalization-gate/tasks.md`

If ledger behavior changes materially, update spec artifacts alongside the code instead of letting them drift.
If graph behavior changes materially, update graph spec artifacts alongside the code instead of letting them drift.
If prompt/hook runtime behavior changes materially, update the corresponding OpenSpec artifacts alongside code.
If chapter finalization behavior changes materially, update the corresponding OpenSpec artifacts alongside code.
If runtime logging behavior changes materially, update the corresponding OpenSpec artifacts alongside code.
If outline behavior changes materially, update the corresponding OpenSpec artifacts alongside code.
If character-card behavior changes materially, update the corresponding OpenSpec artifacts alongside code.
If lead coordinator policy or graph-explorer delegation changes materially, update the corresponding agent-runtime and novel-graph OpenSpec artifacts alongside code.
##章末总结命令
/chapter_done CH-002 chapters/chapter_2.md
