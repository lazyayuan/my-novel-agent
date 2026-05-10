# Tasks: add-neo4j-graph-core

## Implementation

- [x] Add `neo4j` to project dependencies.
- [x] Create `novel_graph.py` for Neo4j config, schema, project reset, controlled updates, lookup, and context rendering.
- [x] Create `graph_seed.py` with hand-curated CH-001 graph seed actions.
- [x] Register structured graph tools in `s_full.py`.
- [x] Update the system prompt to treat graph tools as factual memory and avoid raw Cypher mutations.

## Specs And Docs

- [x] Add `novel-graph` OpenSpec capability.
- [x] Document graph configuration, testing, and current boundaries in project docs.

## Tests

- [x] Test schema initialization and project-scoped reset.
- [x] Test unsupported graph actions are rejected before writes.
- [x] Test seed coverage for core graph layers and ledger mappings.
- [x] Test context brief rendering.
- [x] Keep ledger tests passing.
- [x] Add optional live Neo4j smoke test guarded by `RUN_NEO4J_LIVE=1`.

## Manual Acceptance

- [ ] Run `init_graph_schema(reset_project=True)` against configured Neo4j.
- [ ] Run `import_graph_seed(reset_project=True)`.
- [ ] Request `ask_graph_explorer` for `CH-001` context and confirm the answer includes graph-confirmed chapter events, current states, cognition locks, causal threads, and LedgerRef mappings.
