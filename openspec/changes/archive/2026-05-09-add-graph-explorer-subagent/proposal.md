# OpenSpec Propose: Graph Explorer Subagent

## Why

The current graph tools are intentionally controlled, but the model does not see enough graph contract detail to use them reliably. Important constraints such as supported node kinds, relationship types, timeline rules, action shapes, and project scoping live in code and specs, while prompts only provide a short summary.

This creates avoidable rework:

- agents guess node kinds, relationship names, IDs, or timeline anchors;
- fixed structured graph wrappers cannot answer relationship-heavy or schema-discovery questions reliably;
- main agents either carry too much graph context or proceed without enough evidence;
- uncertain story facts can drift away from the Neo4j graph.

The runtime needs a narrow graph specialist path: main agents delegate graph investigation to a short-lived subagent that can query Neo4j directly through guarded read-only Cypher, then return a compact evidence brief.

## What Changes

- Add a graph-explorer tool profile for the existing short-lived subagent mechanism, reached through an `ask_graph_explorer` tool.
- Expose `ask_graph_explorer` to lead, `plan_agent`, `writer_agent`, and `finalize_agent`.
- Give the graph explorer a dedicated prompt, graph contract context in the task packet, and one direct graph read tool: `graph_read_cypher`.
- Add a guarded `graph_read_cypher` read path for graph explorer use only.
- Add graph contract rendering from existing graph constants and rules instead of duplicating hardcoded lists across prompts.
- Strengthen prompt rules so existing facts, timelines, cognition locks, relationships, ledger mappings, and graph update candidates must be checked through graph explorer delegation.
- Keep implementation extensible and structurally clear by separating:
  - graph read validation in `novel_graph.py`;
  - agent/tool exposure policy in `teammate_policy.py` or a nearby policy helper;
  - subagent orchestration in `s_full.py`;
  - graph specialist behavior in Markdown prompt files.

## Non-Goals

- Do not add a new persistent fixed teammate.
- Do not add a second subagent runtime or duplicate the existing model/tool loop.
- Do not expose raw or write-capable Cypher to lead, fixed teammates, or generic subagents.
- Do not expose `update_graph` to the graph explorer.
- Do not let graph explorer mutate files, ledgers, character cards, outlines, chapters, or graph state.
- Do not replace the reviewed `/finalize_apply` graph mutation flow.
- Do not move implementation into `src/` or reorganize the package layout.
- Do not implement automatic graph extraction from arbitrary chapter text in this change.

## Capabilities

### Modified Capabilities

- `agent-runtime`: graph explorer delegation tool, graph specialist prompt, role tool policy, and graph-check workflow rules.
- `novel-graph`: guarded read-only Cypher, graph contract rendering, and metadata/schema discovery support.

## Impact

- Affected code: `s_full.py`, `novel_graph.py`, `teammate_policy.py`, prompt files under `prompts/`, graph and runtime policy tests.
- Affected specs: `agent-runtime`, `novel-graph`.
- Existing graph mutation tools remain controlled and reviewed.
- Existing fixed teammate write restrictions remain unchanged.
- Runtime structure should stay small-helper oriented so future specialist subagent profiles can be added without rewriting or copying the main subagent loop.
