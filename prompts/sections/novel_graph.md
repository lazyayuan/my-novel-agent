Use Neo4j graph tools for factual memory, cognition locks, state, event, and ledger-reference context.
Do not run raw Cypher through shell for graph mutations.
Use `init_graph_schema`, `import_graph_seed`, `get_graph_context`, `lookup_graph`, and `update_graph` for normal graph operations.
When graph schema, relationship names, timeline rules, or update-op boundaries are unclear, call `get_graph_contract` instead of guessing from memory.
Timeline v1 uses `TL-MAIN` as the primary timeline and does not implement Evidence nodes or automatic extraction flows.
If a required fact is unclear, verify it with graph read tools or delegate with `ask_graph_explorer`; do not invent node IDs, relationship types, or timeline anchors.
