# Design: Graph Explorer Subagent

## Boundary

This change adds a read-only graph investigation path. It does not change graph storage rules, finalization apply order, ledger behavior, character-card behavior, or chapter writing ownership.

The graph explorer is not a new agent mechanism. It should reuse the existing short-lived subagent model/tool loop, with the runner refactored only as needed to accept named tool profiles and prompt names.

The implementation must keep the current root-level module structure clear:

- `novel_graph.py` owns Neo4j configuration, graph constants, graph contract rendering for delegation packets, and Cypher read validation.
- `s_full.py` owns orchestration, tool dispatch, and the shared short-lived subagent runner only.
- `teammate_policy.py` or a small adjacent policy helper owns which roles receive `ask_graph_explorer`.
- `prompts/agents/graph_explorer.md` owns specialist behavior.
- Existing prompt sections should be reused or extended instead of duplicating full system prompts.

Avoid broad inline branching in the model loops. Prefer named helpers for subagent profiles, graph explorer tool schemas, handlers, prompt selection, and input packet construction.

## Delegation Tool

Add `ask_graph_explorer` as the only public entrypoint into the specialist path.

Inputs:

- `question` (required): the graph question to answer.
- `current_chapter`: optional `CH-###` anchor.
- `scene_id`: optional scene anchor.
- `character_ids`: optional list of character IDs.
- `ledger_ids`: optional list of ledger IDs.
- `context`: optional concise caller-supplied uncertainty, draft claim, or excerpt.
- `source_paths`: optional workspace-relative anchors supplied by the caller for traceability. The graph explorer does not receive a file-read tool.
- `max_rows`: optional result cap, bounded by the host.

The tool should create a task packet for the graph explorer instead of forwarding the caller's whole conversation. The packet includes the question, supplied anchors, small caller context, source path anchors, graph contract reminder, and expected output format.

Output should be concise and evidence-focused:

- confirmed graph facts;
- relevant node IDs and relationship types;
- queries or lookup methods used;
- unresolved uncertainty;
- warnings about contradictions or missing graph data;
- recommended next graph lookups or reviewed update candidates when useful.

## Graph Explorer Profile

The graph explorer is a profile of the existing short-lived subagent runner, not a teammate and not a separate runtime. It runs with a dedicated prompt and a single direct graph read primitive:

- `graph_read_cypher`

It must not receive:

- `bash`
- `read_file`
- `write_file`
- `edit_file`
- `update_graph`
- `get_graph_contract`
- `get_graph_context`
- `lookup_graph`
- ledger/card mutation tools
- task, teammate, background, or shutdown tools

Graph database evidence remains the source of truth for existing story facts. If caller-supplied context and graph data disagree, the explorer reports the conflict instead of resolving it silently.

## Read-Only Cypher

Add `NovelGraphStore.read_cypher(cypher, params=None, limit=None)` and a wrapper tool `graph_read_cypher`.

The guard should be allowlist-first:

- allow data reads that begin with read clauses such as `MATCH`, `OPTIONAL MATCH`, or `WITH` and end in `RETURN`;
- allow Neo4j metadata calls needed for discovery, including labels, relationship types, and property keys;
- reject multi-statement input;
- reject write/admin clauses and procedure families such as create, merge, set, delete, remove, drop, call dbms, index/constraint changes, load csv, apoc writes, and transaction control;
- enforce a bounded `LIMIT` through host-side validation or query wrapping;
- require project scoping for data reads by requiring `$project_id` usage or an equivalent `project_id` predicate.

The implementation should inject `project_id` into params from the current graph config. Returned rows must use the existing JSON-safe conversion path.

Metadata queries may be unscoped because labels, relationship types, and property keys describe database structure rather than project data. Data queries must remain project-scoped.

## Graph Contract

Keep generated graph contract rendering for the `ask_graph_explorer` task packet. Do not expose a separate `get_graph_contract` model tool to lead, fixed teammates, or graph explorer.

The contract should be generated from existing source-of-truth constants and current rules, not manually duplicated across multiple prompts:

- supported node kinds;
- supported relationship types;
- supported controlled update ops;
- project namespace identity rules;
- main timeline rules including `TL-MAIN`, `Timeline`, `TimePoint`, `TimeSpan`, and allowed timeline relationships;
- reminder that Evidence nodes and automatic extraction are not implemented.

The summary form should be compact enough for frequent delegation use. If graph explorer needs live schema discovery, it should use approved Neo4j metadata read queries through `graph_read_cypher`.

## Role Policy

Expose `ask_graph_explorer` by default to:

- lead
- `plan_agent`
- `writer_agent`
- `finalize_agent`

Do not expose `graph_read_cypher`, `get_graph_context`, or `lookup_graph` directly to those roles. Fixed teammate write restrictions and mutation exclusions remain unchanged.

This policy should be centralized with existing tool policy helpers so future specialist tools and subagent profiles can be added by extending policy data rather than editing several loops.

## Prompt Workflow

Add a graph explorer prompt that requires:

- check the graph before answering existing factual, timeline, relationship, state, belief, or ledger-mapping questions;
- prefer narrow reads and metadata discovery over broad graph dumps;
- cite graph evidence by IDs and relationship types;
- mark facts as graph-confirmed, source-text-only, or unknown;
- never invent missing graph facts;
- never propose mutation as if it has been applied.

Update lead and fixed teammate prompt guidance so unclear graph-backed facts must trigger `ask_graph_explorer`. The hard rule applies especially to cognition locks, timeline order, current states, relationship claims, ledger mappings, and finalization graph action candidates.

## Compatibility

Public graph fact reads converge on `ask_graph_explorer`. `graph_read_cypher` is limited to the graph explorer path, and legacy `get_graph_context` / `lookup_graph` wrappers are no longer recommended model tools.

Existing review-before-mutation remains unchanged:

- finalization may draft graph actions;
- humans review the JSON;
- `/finalize_apply CH-###` revalidates and applies controlled actions.

No live Neo4j smoke test should run by default in normal unit test suites. Live tests should remain opt-in through environment variables.
