# My Novel Agent

A Python 3.9+ prototype for a novel-writing agent with a runnable Anthropic-powered REPL, a working "three-ledger" story loop, and a first Neo4j cognitive-graph foundation.

## Current Scope

The codebase currently implements:

- a single entrypoint REPL in `s_full.py`
- a dedicated ledger domain module in `novel_ledgers.py`
- a dedicated Neo4j graph module in `novel_graph.py`
- a hand-curated CH-001 graph seed in `graph_seed.py`
- the three-ledger workflow for `desire`, `cost`, and `info_gap`
- structured graph tools for schema setup, seed import, lookup, controlled updates, and writer-safe context briefs
- OpenSpec artifacts for the implemented change in `openspec/changes/add-three-ledger-loop/`
- OpenSpec artifacts for the graph core in `openspec/changes/add-neo4j-graph-core/`
- automated ledger and graph tests in `tests/`

Automatic chapter-to-graph extraction is still future work. The current graph layer uses explicit tools and a deterministic CH-001 seed.

## Repository Layout

- `s_full.py` - main REPL, tool wiring, prompt, task/team helpers
- `novel_ledgers.py` - ledger parsing, validation, rendering, ID generation, and updates
- `novel_graph.py` - Neo4j graph schema, project reset, structured writes, lookup, and context rendering
- `graph_seed.py` - hand-curated CH-001 graph seed actions
- `tests/test_novel_ledgers.py` - regression tests for ledger behavior
- `tests/test_novel_graph.py` - regression tests for graph behavior
- `docs/architecture.md` - current implemented architecture
- `docs/runbook.md` - setup, smoke tests, and troubleshooting
- `design/` - longer-term product and architecture notes
- `openspec/` - change artifacts and specs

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

Built-in REPL helpers:

- `/compact`
- `/tasks`
- `/team`
- `/inbox`

## Test

```powershell
python -m unittest tests.test_novel_ledgers -v
python -m unittest tests.test_novel_graph -v
```

Optional live Neo4j smoke test:

```powershell
$env:RUN_NEO4J_LIVE='1'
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

## Graph Storage

Neo4j graph nodes use a shared `GraphNode` label plus a domain label such as `Character` or `Event`. Every node is scoped by `project_id` and `uid="{project_id}:{id}"`, so reset operations only delete the current project namespace.

The first graph seed covers CH-001 and the current ledger set. Use `import_graph_seed(reset_project=True)` from the REPL when you want to rebuild this project's graph data.

## Docs

- [docs/architecture.md](docs/architecture.md)
- [docs/runbook.md](docs/runbook.md)
- [openspec/changes/add-three-ledger-loop/specs/novel-ledgers/spec.md](openspec/changes/add-three-ledger-loop/specs/novel-ledgers/spec.md)
- [openspec/changes/add-neo4j-graph-core/specs/novel-graph/spec.md](openspec/changes/add-neo4j-graph-core/specs/novel-graph/spec.md)

## Design References

These describe the broader roadmap. The shipped graph slice is the controlled Neo4j core plus CH-001 seed, not automatic extraction yet:

- `design/小说助手.md`
- `design/三账本系统：Markdown 轻索引实现方案.md`
- `design/Neo4j 图数据库设计 V2.0.md`
