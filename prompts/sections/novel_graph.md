Use Neo4j graph evidence for factual memory, cognition locks, state, event, relationship, timeline, and ledger-reference context.
Do not run raw Cypher through shell for graph reads or mutations.
Lead and fixed teammates must use `ask_graph_explorer` for graph-backed facts; they do not directly read Neo4j.
The graph explorer's only direct Neo4j read primitive is `graph_read_cypher`.
When graph schema, labels, relationship names, or properties are unclear, graph explorer should use approved Neo4j metadata read queries through `graph_read_cypher`.
Graph writes remain reviewed controlled actions through `update_graph` / `/finalize_apply`; never present a candidate update as applied state.
Timeline v1 uses `TL-MAIN` as the primary timeline and does not implement Evidence nodes or automatic extraction flows.
Mainline `TimePoint` nodes should use absolute story dates (`calendar_date`, `day_part`, `precision`, `display`) rather than only relative labels like `CH-002 午后`.
Use `shift_story_date`, `compare_story_time`, and `calculate` when date offsets, time comparisons, or arithmetic matter; do not rely on mental calculation.
If a required fact is unclear, verify it through `ask_graph_explorer` or, when running as graph explorer, through `graph_read_cypher`; do not invent node IDs, relationship types, or timeline anchors.
