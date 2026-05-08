# Findings

## Initial Search
- Existing public policy still exposes `get_graph_context` and `lookup_graph` to lead and fixed teammates in `teammate_policy.py`.
- `s_full.py` still has wrappers, schemas, handlers, and graph explorer profile tools for `get_graph_context`, `lookup_graph`, `get_graph_contract`, and `read_file`.
- `get_character_cards` wiring currently supplies `graph_context_provider=lambda cid: run_get_graph_context(cid)`.
- `/chapter_done` / finalization wiring currently supplies `graph_context_provider=lambda chapter_id: run_get_graph_context(chapter_id)`.
- Prompt and doc files still instruct direct `get_graph_context` / `lookup_graph` usage.

## User-Supplied Scope
- Lead and fixed teammates keep `ask_graph_explorer`.
- Lead and fixed teammates must not receive direct `graph_read_cypher`, `get_graph_context`, or `lookup_graph`.
- Graph explorer profile should only receive `graph_read_cypher` as its direct tool.
- `get_character_cards` should render only caller-provided `graph_context`.
- Finalization drafting should use graph explorer output, not `run_get_graph_context`.

## OpenSpec Drift
- `add-graph-explorer-subagent` currently says the graph explorer receives `graph_read_cypher`, `get_graph_contract`, `get_graph_context`, `lookup_graph`, and `read_file`; this conflicts with the requested new boundary.
- `add-fixed-three-agent-pipeline` and `narrow-lead-to-coordinator` still list `get_graph_context` and `lookup_graph` as lead/fixed teammate tools.
- `add-neo4j-graph-core` still specifies public `get_graph_context` and `lookup_graph` tool scenarios.
- Character-card and finalization designs still name `get_graph_context` as the graph-context source.
