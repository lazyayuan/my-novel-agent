# AGENTS.md

## Project Summary

This repository is a Python 3.9+ novel-agent prototype centered on a single runnable REPL in `s_full.py`, a dedicated ledger domain module in `novel_ledgers.py`, and a Neo4j graph domain module in `novel_graph.py`.

The current implemented product slice is the "three-ledger loop":

- desire ledgers
- cost ledgers
- info-gap ledgers

The second implemented slice is the Neo4j graph core:

- project-scoped graph schema and reset
- controlled graph update actions
- structured graph lookup
- writer-safe graph context briefs
- hand-curated CH-001 graph seed

The codebase uses:

- `anthropic` for the model client
- `python-dotenv` for local environment loading
- `PyYAML` for ledger front matter parsing
- `neo4j` for graph database access
- `unittest` for test coverage

`src/` exists but is currently unused. The real implementation lives in root-level Python files.

## Important Files

- `s_full.py`
  - Main entrypoint and REPL.
  - Owns tool registration, Anthropic loop, task/team/background helpers, and the system prompt.
  - Uses `Path.cwd()` as the workspace root, so run it from the repository root.
- `novel_ledgers.py`
  - Owns ledger storage rules, Markdown/YAML parsing, validation, ID generation, warnings, brief rendering, and update application.
  - Keep ledger business logic here, not in `s_full.py`.
- `novel_graph.py`
  - Owns Neo4j connection/config, schema initialization, project-scoped reset, controlled graph updates, structured lookup, and context brief rendering.
  - Keep graph business logic here, not in `s_full.py`.
- `graph_seed.py`
  - Hand-curated CH-001 graph seed data.
  - This is deterministic seed data, not an automatic extractor.
- `tests/test_novel_ledgers.py`
  - Main regression suite for ledger behavior.
  - Treat these tests as the executable contract for current ledger features.
- `tests/test_novel_graph.py`
  - Regression suite for graph schema/reset, action validation, seed coverage, and context rendering.
- `docs/architecture.md`
  - Human-facing summary of the implemented architecture.
- `docs/runbook.md`
  - Setup, smoke-test, and troubleshooting guide for this repo.
- `openspec/changes/add-three-ledger-loop/`
  - Source of truth for the implemented ledger change: proposal, design, spec, and tasks.
- `openspec/changes/add-neo4j-graph-core/`
  - Source of truth for the implemented graph core change.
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
python -m unittest tests.test_novel_ledgers -v
python -m unittest tests.test_novel_graph -v
```

## Environment and Runtime

- `.env` is loaded automatically by `s_full.py`.
- `MODEL_ID` must be set.
- `ANTHROPIC_BASE_URL` is optional.
- If `ANTHROPIC_BASE_URL` is set, `s_full.py` clears `ANTHROPIC_AUTH_TOKEN` before building the client.
- Graph tools read `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`, and `NEO4J_PROJECT_ID`.
- Do not hardcode Neo4j passwords in tracked files.

The app creates or uses these support directories:

- `.tasks/`
- `.team/`
- `.transcripts/`

Avoid committing generated runtime artifacts from those support directories unless the user explicitly wants them versioned.

`ledgers/` is different: it is project story-state data created by the ledger tools and may be intentionally committed once the project starts using it.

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
- `update_ledgers(...)` is the mutation path.

Do not add new ledger mutations by editing files directly from agent code when the tool path should be used instead.

## Graph Rules

When changing graph behavior, preserve these invariants unless the spec is intentionally changing:

- Every graph node must have `GraphNode`, `project_id`, `id`, `kind`, and `uid`.
- `uid` must be `"{project_id}:{id}"`.
- Project reset must only delete `GraphNode` nodes with the configured `project_id`.
- Raw Cypher mutation tools must not be exposed to the REPL.
- Supported graph mutations must go through `update_graph(...)` controlled actions.
- `get_graph_context(...)` is the writer/planner read path for factual memory and cognition locks.
- CH-001 seed data belongs in `graph_seed.py`; automatic extraction is not implemented yet.

## Editing Guidance

- Keep `s_full.py` focused on orchestration, tool wiring, prompt behavior, and REPL flow.
- Keep parsing, validation, formatting, and ledger state transitions in `novel_ledgers.py`.
- Keep Neo4j schema, validation, update actions, and context rendering in `novel_graph.py`.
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

If ledger behavior changes materially, update spec artifacts alongside the code instead of letting them drift.
If graph behavior changes materially, update graph spec artifacts alongside the code instead of letting them drift.
