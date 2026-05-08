# Tasks: add-graph-explorer-subagent

## OpenSpec

- [x] Create proposal, design, tasks, and spec artifacts for `agent-runtime` and `novel-graph`.

## Graph Module

- [x] Add graph contract rendering from existing node kind, relationship type, action op, namespace, and timeline constants.
- [x] Add `NovelGraphStore.read_cypher(...)` with allowlist-first read validation, mutation/admin rejection, project-scope enforcement, metadata-query support, and bounded limits.
- [x] Add host wrapper function for `graph_read_cypher` and embed generated graph contract context in `ask_graph_explorer` packets.
- [x] Keep read validation helpers small, named, and testable inside `novel_graph.py`.

## Runtime And Tool Policy

- [x] Add `ask_graph_explorer` tool schema and handler.
- [x] Refactor the existing short-lived subagent runner to accept named prompt/tool profiles without duplicating the model/tool loop.
- [x] Add graph explorer-specific `graph_read_cypher` tool schema and handler without exposing it in the global `TOOLS` list.
- [x] Add centralized role policy so lead and fixed teammates receive `ask_graph_explorer`, while only graph explorer receives `graph_read_cypher` and no role receives public `get_graph_context` / `lookup_graph`.
- [x] Keep graph explorer orchestration factored into helpers rather than broad inline branching in `run_subagent(...)`.
- [x] Confirm no second subagent runtime or copied model loop is introduced.
- [x] Preserve existing lead, teammate, and finalization mutation boundaries.

## Prompts

- [x] Add `prompts/agents/graph_explorer.md`.
- [x] Update graph prompt section with hard graph-check rules for unclear facts, timelines, cognition locks, state, relationships, and finalization graph candidates.
- [x] Update lead, plan, writer, and finalize guidance to delegate unclear graph questions through `ask_graph_explorer`.
- [x] Ensure prompt content references generated graph contract packet context and Neo4j metadata reads instead of manually duplicating long schema lists.

## Tests

- [x] Extend graph tests for graph contract rendering.
- [x] Test read-only Cypher accepts scoped data reads and metadata discovery queries.
- [x] Test read-only Cypher rejects mutation/admin clauses, multi-statement input, unsafe procedures, unscoped data reads, and excessive limits.
- [x] Extend teammate/lead policy tests for `ask_graph_explorer` exposure and direct `graph_read_cypher` exclusion.
- [x] Add prompt runtime tests for graph explorer prompt loading and hard graph-check guidance.
- [x] Add wiring tests for graph explorer tool isolation.
- [x] Run `python -m unittest tests.test_novel_graph -v`.
- [x] Run `python -m unittest tests.test_teammate_policy -v`.
- [x] Run `python -m unittest tests.test_prompt_runtime -v`.
- [x] Run `python -m unittest tests.test_lead_tool_wiring -v`.

## Documentation And Acceptance

- [x] Update README, architecture docs, and runbook with graph explorer workflow and live smoke instructions.
- [x] Review the implementation for clear structure, centralized policy, small helper boundaries, and future specialist profile extensibility.
- [x] Start `python s_full.py` and confirm lead plus fixed teammates can see `ask_graph_explorer`.
- [ ] With Neo4j env vars available, run a live graph explorer smoke query that checks labels, relationship types, and a project-scoped data lookup. (`NEO4J_PASSWORD` unavailable in current shell)
