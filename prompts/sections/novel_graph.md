Use Neo4j graph tools for factual memory, cognition locks, state, event, and ledger-reference context.
Do not run raw Cypher through shell for graph mutations.
Use `init_graph_schema`, `import_graph_seed`, `get_graph_context`, `lookup_graph`, and `update_graph`.
Timeline v1 is the main story timeline only: use `Timeline`, `TimePoint`, and `TimeSpan` nodes plus `HAS_TIMELINE`, `HAS_TIMEPOINT`, `AT_TIME`, `DURING`, `VALID_FROM`, `VALID_TO`, `FORMED_AT`, `INVALIDATED_AT`, and `ESTABLISHED_AT` relationships.
Keep `TL-MAIN` as the primary timeline; do not create Evidence nodes or automatic extraction flows.
