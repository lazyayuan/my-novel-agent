# My Novel Agent

A Python 3.9+ prototype for a novel-writing agent with a runnable Anthropic-powered REPL, a working "three-ledger" story loop, a first Neo4j cognitive-graph foundation, a Markdown-driven prompt plus lead-hook runtime, a local runtime logger, and a host-enforced chapter finalization gate.

## Current Scope

The codebase currently implements:

- a single entrypoint REPL in `s_full.py`
- a dedicated ledger domain module in `novel_ledgers.py`
- a story outline domain module in `novel_outlines.py`
- a dedicated Neo4j graph module in `novel_graph.py`
- a character card domain module in `character_cards.py`
- a Markdown-driven prompt runtime in `prompt_runtime.py`
- a lead-loop hook runtime in `hook_runtime.py`
- a local runtime debug logger in `runtime_logging.py`
- a host-enforced chapter finalization gate in `chapter_finalization.py`
- a fixed three-agent teammate pipeline (`plan_agent`, `writer_agent`, `finalize_agent`) with owned-task routing
- a narrowed lead coordinator tool surface for routing, context inspection, and teammate verification
- committed prompt definitions under `prompts/agents/` and `prompts/sections/`
- a hand-curated CH-001 graph seed in `graph_seed.py`
- the three-ledger workflow for `desire`, `cost`, and `info_gap`
- structured graph tools for schema setup, seed import, lookup, controlled updates, main timeline anchors, and writer-safe context briefs
- a graph-explorer delegation tool (`ask_graph_explorer`) that reuses the short-lived subagent loop with graph-only read tooling
- OpenSpec artifacts for the implemented change in `openspec/changes/add-three-ledger-loop/`
- OpenSpec artifacts for the graph core in `openspec/changes/add-neo4j-graph-core/`
- OpenSpec artifacts for the main timeline layer in `openspec/changes/add-main-timeline-layer/`
- OpenSpec artifacts for the prompt/hook runtime in `openspec/changes/add-prompt-hook-runtime/`
- OpenSpec artifacts for chapter finalization in `openspec/changes/add-chapter-finalization-gate/`
- OpenSpec artifacts for runtime logging in `openspec/changes/add-runtime-debug-logging/`
- OpenSpec artifacts for non-lead runtime logging in `openspec/changes/add-nonlead-runtime-logging/`
- OpenSpec artifacts for outlines and character cards in `openspec/changes/add-character-card-outline-system/`
- OpenSpec artifacts for the fixed teammate pipeline in `openspec/changes/add-fixed-three-agent-pipeline/`
- OpenSpec artifacts for the narrowed lead coordinator in `openspec/changes/narrow-lead-to-coordinator/`
- OpenSpec artifacts for graph-explorer delegation in `openspec/changes/add-graph-explorer-subagent/`
- automated prompt, hook, runtime logging, ledger, graph, and finalization tests in `tests/`
- automated outline and character-card tests in `tests/`

Unreviewed automatic chapter-to-graph extraction is still future work. New chapter completion uses a review JSON before the host applies ledger or graph actions, and manual `/chapter_done` drafts may include main timeline graph actions.

## Repository Layout

- `s_full.py` - main REPL, tool wiring, prompt, task/team helpers
- `prompt_runtime.py` - prompt assembly from `prompts/agents/*.md` and `prompts/sections/*.md`
- `hook_runtime.py` - local hook execution for lead-loop `SessionStart`, `PreToolUse`, and `PostToolUse`
- `runtime_logging.py` - local JSONL runtime event logging with redaction and truncation
- `chapter_finalization.py` - explicit chapter completion drafts, review/apply, stale detection, and next-chapter guard
- `prompts/` - committed system prompt content for lead, teammate, and subagent roles
- `.hooks.example.json` - example local hook configuration template
- `novel_ledgers.py` - ledger parsing, validation, dry-run validation, rendering, ID generation, and updates
- `novel_outlines.py` - canonical outline path resolution, fallback loading, validation, and brief assembly
- `novel_graph.py` - Neo4j graph schema, project reset, action preflight, structured writes, lookup, and context rendering
- `character_cards.py` - raw card reading by ID, full-content dry-run validation, and reviewed updates
- `teammate_policy.py` - fixed teammate roles, tool policy, ownership checks, and write path restrictions
- `prompts/agents/graph_explorer.md` - specialist short-lived graph investigation prompt
- `graph_seed.py` - hand-curated CH-001 graph seed actions
- `tests/test_prompt_runtime.py` - prompt assembly and reload regression tests
- `tests/test_hook_runtime.py` - hook trust, matcher, and result-contract regression tests
- `tests/test_runtime_logging.py` - runtime logging and redaction regression tests
- `tests/test_novel_ledgers.py` - regression tests for ledger behavior
- `tests/test_novel_outlines.py` - regression tests for canonical/legacy outline brief behavior
- `tests/test_novel_graph.py` - regression tests for graph behavior
- `tests/test_character_cards.py` - regression tests for raw card reading and full-content reviewed updates
- `tests/test_chapter_finalization.py` - regression tests for chapter finalization status and apply flow
- `tests/test_teammate_policy.py` - fixed teammate role policy and ownership/write restriction tests
- `tests/test_lead_tool_wiring.py` - narrowed lead model tool wiring and graph-explorer boundary tests
- `docs/architecture.md` - current implemented architecture
- `docs/runbook.md` - setup, smoke tests, and troubleshooting
- `design/` - longer-term product and architecture notes
- `openspec/` - change artifacts and specs

Prompt content is committed under `prompts/`.
Local hook config is read from `.hooks.json` only when `.hooks.trusted` exists.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

## Required Environment

`python-dotenv` is used automatically by `s_full.py`, so local variables can live in `.env`.

- `MODEL_ID` - required
- `ANTHROPIC_BASE_URL` - optional
- `NOVEL_AGENT_LOG` - optional, set `0`, `false`, or `off` to disable runtime logging
- `NOVEL_AGENT_LOG_MAX_CHARS` - optional max string length per logged field (default `20000`)
- `NEO4J_URI` - optional, defaults to `bolt://39.105.23.68:7687`
- `NEO4J_USERNAME` - optional, defaults to `neo4j`
- `NEO4J_PASSWORD` - required only when using graph tools
- `NEO4J_DATABASE` - optional Neo4j database name
- `NEO4J_PROJECT_ID` - optional, defaults to `my-novel-agent`

If `ANTHROPIC_BASE_URL` is set, the agent clears `ANTHROPIC_AUTH_TOKEN` before constructing the Anthropic client.

## Run

Start the REPL from the repository root:

```powershell
python s_full.py
```

On startup, the runtime ensures fixed teammates are present and ready:

- `plan_agent`
- `writer_agent`
- `finalize_agent`

The lead agent is a coordinator for this fixed pipeline. It can inspect story context, manage persistent tasks, message teammates, read its inbox, approve plans, use `TodoWrite` for short local coordination, use `load_skill` for procedural guidance, and delegate uncertain graph-backed facts through `ask_graph_explorer`. It does not receive shell, file-write, direct subagent spawning (`task`), background-command, teammate-spawn, or story-state mutation tools.

Default chapter work should be routed through owned tasks:

1. Lead creates an owned planning task for `plan_agent`.
2. Lead creates an owned writing task for `writer_agent`, blocked by planning when needed.
3. Lead creates an owned finalization-draft task for `finalize_agent`, blocked by writing when needed.
4. Any role can delegate unresolved graph facts to `ask_graph_explorer` before committing factual claims.
5. The user reviews the generated finalization JSON and runs `/finalize_apply CH-###`.

Built-in REPL helpers:

- `/compact`
- `/tasks`
- `/team`
- `/inbox`
- `/chapter_status`
- `/chapter_done CH-### chapters/chapter_N.md`
- `/finalize_apply CH-###`
- `/finalize_retry_graph CH-###`
- `/finalize_skip CH-### <reason>`

Runtime debug logs are written by default to `.logs/session_<timestamp>_<pid>.jsonl` with sensitive-field redaction and long-field truncation. Coverage includes lead-loop events, teammate internals (fixed and generic), subagent internals (`task` tool), and chapter finalization command outcomes.

## Prompt And Hook Runtime

- Lead, fixed-teammate, generic teammate, and subagent system prompts are assembled from Markdown files under:
  - `prompts/agents/*.md`
  - `prompts/sections/*.md`
- Prompt files are re-read on each model call, so prompt edits take effect without restart.
- Hook execution is local and disabled by default.
  - Create `.hooks.json` from `.hooks.example.json`
  - Create `.hooks.trusted` to enable hook execution in this workspace
  - Supported lead-loop events: `SessionStart`, `PreToolUse`, `PostToolUse`

## Test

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

Optional live Neo4j smoke test:

```powershell
$env:RUN_LIVE_SMOKE='1'
python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

## Ledger Storage

Ledger files are stored under:

```text
ledgers/
  desire/
  cost/
  info_gap/
```

Each ledger type is further split into `active/`, `locked/`, and `archived/`. The directories are created on demand by the ledger module.

## Outline And Character Card Storage

Story outlines use canonical Markdown paths:

```text
planning/outlines/global.md
planning/outlines/volumes/VOL-###.md
planning/outlines/chapters/CH-###.md
```

Chapter outline loading is canonical-only and reads `planning/outlines/chapters/CH-###.md`.

Character base cards live under:

```text
characters/base/<character_id>.md
```

Character cards are read as author-maintained raw Markdown and are not rewritten on read.
Existing `Dark Vectors` headings or prose are treated as ordinary Markdown text, not a system-recognized field.

## Graph Storage

Neo4j graph nodes use a shared `GraphNode` label plus a domain label such as `Character`, `Event`, or `TimePoint`. Every node is scoped by `project_id` and `uid="{project_id}:{id}"`, so reset operations only delete the current project namespace.

The first graph seed covers CH-001, the current ledger set, and the primary `TL-MAIN` timeline with chapter time points. Use `import_graph_seed(reset_project=True)` from the REPL when you want to rebuild this project's graph data.

Graph contract and specialist read workflow:

- `ask_graph_explorer(...)` delegates to a short-lived graph profile with generated graph contract context in the task packet.
- guarded `graph_read_cypher` is available only inside the graph explorer profile, not lead/fixed teammate global tool lists.
- `get_graph_context` and `lookup_graph` are not public model tools; use `ask_graph_explorer` directly when graph facts are needed.

## Chapter Finalization

After a chapter file is ready, run:

```powershell
/chapter_done CH-002 chapters/chapter_2.md
```

The host writes a review draft to `planning/finalizations/CH-002.json`. The draft may include timeline `graph_actions` such as `TimePoint` nodes and `AT_TIME` links. Review or edit that JSON, then run:

```powershell
/finalize_apply CH-002
```

Draft JSON may also include reviewed `card_actions` for `characters/base/` updates. Apply order is ledgers, then character cards, then graph actions. If the chapter file changes after the draft is generated, apply is refused until `/chapter_done` is run again. If Neo4j is unavailable after ledger and card updates succeed, graph status becomes `pending` and can be retried with `/finalize_retry_graph CH-002`. `CH-001` is treated as the current legacy seeded baseline.

## Docs

- [docs/architecture.md](docs/architecture.md)
- [docs/runbook.md](docs/runbook.md)
- [openspec/changes/add-prompt-hook-runtime/specs/agent-runtime/spec.md](openspec/changes/add-prompt-hook-runtime/specs/agent-runtime/spec.md)
- [openspec/changes/add-three-ledger-loop/specs/novel-ledgers/spec.md](openspec/changes/add-three-ledger-loop/specs/novel-ledgers/spec.md)
- [openspec/changes/add-neo4j-graph-core/specs/novel-graph/spec.md](openspec/changes/add-neo4j-graph-core/specs/novel-graph/spec.md)
- [openspec/changes/add-main-timeline-layer/specs/novel-graph/spec.md](openspec/changes/add-main-timeline-layer/specs/novel-graph/spec.md)
- [openspec/changes/add-chapter-finalization-gate/specs/chapter-finalization/spec.md](openspec/changes/add-chapter-finalization-gate/specs/chapter-finalization/spec.md)
- [openspec/changes/add-nonlead-runtime-logging/specs/runtime-logging/spec.md](openspec/changes/add-nonlead-runtime-logging/specs/runtime-logging/spec.md)
- [openspec/changes/add-character-card-outline-system/specs/story-outlines/spec.md](openspec/changes/add-character-card-outline-system/specs/story-outlines/spec.md)
- [openspec/changes/add-character-card-outline-system/specs/character-cards/spec.md](openspec/changes/add-character-card-outline-system/specs/character-cards/spec.md)
- [openspec/changes/add-fixed-three-agent-pipeline/specs/agent-runtime/spec.md](openspec/changes/add-fixed-three-agent-pipeline/specs/agent-runtime/spec.md)
- [openspec/changes/narrow-lead-to-coordinator/specs/agent-runtime/spec.md](openspec/changes/narrow-lead-to-coordinator/specs/agent-runtime/spec.md)
- [openspec/changes/add-graph-explorer-subagent/specs/agent-runtime/spec.md](openspec/changes/add-graph-explorer-subagent/specs/agent-runtime/spec.md)
- [openspec/changes/add-graph-explorer-subagent/specs/novel-graph/spec.md](openspec/changes/add-graph-explorer-subagent/specs/novel-graph/spec.md)

## Design References

These describe the broader roadmap. The shipped graph slice is the controlled Neo4j core plus CH-001 seed, not automatic extraction yet:

- `design/小说助手.md`
- `design/三账本系统：Markdown 轻索引实现方案.md`
- `design/Neo4j 图数据库设计 V2.0.md`
