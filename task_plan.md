# Task Plan: Graph Explorer Read Convergence

## Goal
Converge graph fact reads so lead and fixed teammates use `ask_graph_explorer`, and the graph explorer profile directly receives only `graph_read_cypher`.

## Phases
- [complete] Map existing graph tool surfaces, prompts, finalization/card call sites, tests, and OpenSpec drift.
- [complete] Update runtime/tool policy boundaries and remove public `get_graph_context` / `lookup_graph` exposure.
- [complete] Update character-card and finalization graph-context flows to avoid implicit direct graph context reads.
- [complete] Update prompts, docs, and OpenSpec artifacts to reflect the new graph read path.
- [complete] Update and run targeted unittest suites.

## Decisions
- Preserve graph mutation flow through reviewed `update_graph` / `/finalize_apply`.
- Preserve `NovelGraphStore.read_cypher(...)` and its read guard as the only direct graph-read primitive.

## Errors Encountered
| Error | Attempt | Resolution |
|---|---|---|
