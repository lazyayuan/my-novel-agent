# Design: Neo4j 动态认知图谱核心地基

## Boundary

三账本继续管理读者欲望、代价和信息差的操盘节奏。Neo4j 管事实层：章节结构、事件、实体、状态、角色认知、信息差结构、因果链，以及账本引用。

第一版坚持受控入口：Agent 不能通过工具直接执行 raw Cypher。所有写入必须走结构化 action，以便校验节点类型、关系类型和项目命名空间。

## Storage Contract

所有图谱节点都带共同标签 `GraphNode` 和领域标签，例如 `GraphNode:Character`。每个节点必须包含：

- `uid = "{project_id}:{id}"`
- `project_id`
- `id`
- `kind`

第一版支持核心六层：

- 文本层：`Novel`、`Volume`、`Chapter`、`Scene`
- 事件层：`Event`
- 实体层：`Character`、`Faction`、`Location`、`Item`、`Concept`、`WorldRule`
- 状态层：`State`
- 认知层：`Truth`、`Belief`、`Secret`、`InfoGap`
- 操盘映射层：`LedgerRef`、`Hook`、`Payoff`

事实型节点预留 `source_chapter`、`source_scene`、`source_quote`、`confidence`，为后续 Evidence 层升级留接口。

## Tool Surface

`init_graph_schema(reset_project=False)` creates constraints and indexes. If `reset_project=True`, it only deletes nodes matching the configured `project_id`.

`import_graph_seed(reset_project=False)` imports the hand-curated CH-001 seed. If reset is enabled, it first resets only the configured project namespace.

Public model-facing graph fact reads go through `ask_graph_explorer`. The graph explorer profile directly receives only `graph_read_cypher`, whose guard enforces read-only behavior, project scoping, metadata-query allowlisting, bounded limits, and JSON-safe rows.

Legacy `get_graph_context(...)` and `lookup_graph(...)` helpers may remain inside `novel_graph.py` for compatibility or migration, but they are not the recommended public tool surface for lead, fixed teammates, or graph explorer.

`update_graph(actions)` accepts only:

- `upsert_node`
- `upsert_relationship`
- `replace_current_state`
- `record_belief`
- `record_info_gap`
- `link_ledger_ref`

## Reset Safety

The reset query is intentionally scoped:

```cypher
MATCH (n:GraphNode {project_id: $project_id}) DETACH DELETE n
```

It must never clear the whole Neo4j database.

## Seed Strategy

CH-001 is seeded by hand from `chapters/chapter_1.md`, `planning/chapter_1_plan.md`, and existing ledger files. This keeps the first graph truthful and deterministic while postponing automatic extraction to a later phase.
