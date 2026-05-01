# Runbook

## Setup

Create a virtual environment and install dependencies:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

## Environment Variables

Loaded automatically from `.env` by `s_full.py`.

- `MODEL_ID` - required model identifier
- `ANTHROPIC_BASE_URL` - optional alternate base URL
- `NEO4J_URI` - optional graph URI, defaults to `bolt://39.105.23.68:7687`
- `NEO4J_USERNAME` - optional graph username, defaults to `neo4j`
- `NEO4J_PASSWORD` - required only when using graph tools
- `NEO4J_DATABASE` - optional graph database
- `NEO4J_PROJECT_ID` - optional graph namespace, defaults to `my-novel-agent`

## Start The Agent

Run from the repository root:

```powershell
python s_full.py
```

Why root matters:

- `s_full.py` uses `Path.cwd()` for workspace-relative paths
- ledger data is created under `./ledgers/`
- task, team, and transcript directories are created under the current repo
- graph seed data is imported into Neo4j under the configured `NEO4J_PROJECT_ID`

## Smoke Tests

Run the regression suite:

```powershell
python -m unittest tests.test_novel_ledgers -v
python -m unittest tests.test_novel_graph -v
```

Quick manual smoke test:

1. Start `python s_full.py`
2. Request a brief for `CH-001`
3. Add one ledger of each type through `update_ledgers`
4. Request a brief for `CH-002`
5. Lock or archive one ledger and confirm the brief behavior

These steps match the manual acceptance checklist in `openspec/changes/add-three-ledger-loop/tasks.md`.

Graph smoke test:

1. Set `NEO4J_PASSWORD` in `.env` or the shell
2. Start `python s_full.py`
3. Ask the agent to run `init_graph_schema` with `reset_project=true`
4. Ask the agent to run `import_graph_seed` with `reset_project=true`
5. Ask for `get_graph_context` for `CH-001`
6. Confirm the brief includes events, current states, cognition locks, causal threads, and LedgerRef mappings

Optional automated live smoke test:

```powershell
$env:RUN_NEO4J_LIVE='1'
python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

## Ledger Data Notes

- Ledger directories are created automatically when the ledger module is first used.
- `ledgers/` is project data, not just disposable runtime output.
- `.tasks/`, `.team/`, and `.transcripts/` are runtime support directories.

## Graph Data Notes

- The graph module does not store Neo4j credentials in code.
- Project reset deletes only `GraphNode` nodes with the configured `project_id`.
- CH-001 graph data is seeded from `graph_seed.py`; automatic extraction is not implemented yet.
- The REPL intentionally exposes structured graph tools, not raw Cypher mutation tools.

## Troubleshooting

### `MODEL_ID` is missing

Set `MODEL_ID` in `.env` or in the shell before starting the REPL.

### The agent writes files in the wrong place

Make sure you launched `python s_full.py` from the repository root. The program uses the current working directory as its workspace root.

### Ledger updates fail validation

Check for:

- invalid `CH-###` chapter IDs
- missing required action fields
- invalid ledger IDs or type mismatches
- invalid `archive_reason` for the ledger type

### Graph tools cannot connect

Check `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, and `NEO4J_DATABASE`. The Browser URL uses port `7474`; the Python driver normally uses Bolt on port `7687`.

### Graph reset did not remove old data

Confirm `NEO4J_PROJECT_ID` matches the namespace used when data was imported. Reset is intentionally project-scoped and will not delete other project data.

### A story-state change was made by editing ledger files directly

Prefer `update_ledgers(...)` for mutations so validation, history updates, warnings, and file moves all stay consistent.
